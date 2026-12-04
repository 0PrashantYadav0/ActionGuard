"""Gateway-owned executor (#9): end to end against the local test payments service."""
import contextlib
import http.client
import io
import json
import os
import queue
import socket
import stat
import threading
import time
import unittest
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from actionguard import Blocked, Guard, testservice
from actionguard.executor import ExecutionFailed, canonical, digest, payment_tool
from test_hardening import StubGuard, TempGateway, act

TOKEN = "pay-tok-7f3c9a1e5b2d"  # the downstream credential: must never leave the gateway
VENDOR = "ACME-VENDOR-0001"


def registry(url, token=TOKEN, timeout=2.0):
    tool = payment_tool(url, token, timeout)
    return {tool.name: tool}


class ExecutorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.svc, cls.svc_url = testservice.start(TOKEN)
        cls.addClassCleanup(cls.svc.server_close)
        cls.addClassCleanup(cls.svc.shutdown)

    def setUp(self):
        self.svc.payments.clear()
        self.t = TempGateway()
        self.t.options = {"registry": registry(self.svc_url)}
        self.t.start()
        self.addCleanup(self.t.__exit__, None, None, None)

    # --- helpers ----------------------------------------------------------------
    def submit(self, amount=50, token="tok-bot1", **extra):
        code, action = self.t.call("/v1/actions", {"tool": "transfer_funds", "args": {
            "amount": amount, "to_account": VENDOR, **extra}}, token=token)
        self.assertEqual(code, 201, action)
        return action

    def execute(self, aid, key="k1", token="tok-bot1", **body):
        return self.t.call(f"/v1/actions/{aid}/execute", {"idempotency_key": key, **body}, token=token)

    def payments(self):
        return len(self.svc.payments)

    def payload(self, aid):
        return self.t.gw.store.db.execute("SELECT * FROM p.payloads WHERE action_id=?", (aid,)).fetchone()

    def events(self, aid):
        rows = self.t.gw.store.db.execute("SELECT event, data FROM audit WHERE action_id=? ORDER BY seq", (aid,))
        return [(r["event"], json.loads(r["data"])) for r in rows]

    def restart(self):
        self.t.stop()
        self.t.start()

    # --- authorization paths ------------------------------------------------------
    def test_allow_path_executes_and_returns_result(self):
        a = self.submit(50, memo="invoice 7")
        self.assertEqual((a["status"], a["execution"]), ("allowed", None))
        code, ex = self.execute(a["id"])
        self.assertEqual(code, 200, ex)
        self.assertEqual(ex["state"], "succeeded")
        self.assertEqual(ex["result"], {"payment_id": 1, "amount": 50, "to_account": VENDOR, "memo": "invoice 7"})
        self.assertEqual((ex["idempotency_key"], ex["args_digest"], ex["policy_digest"]),
                         ("k1", digest({"amount": 50, "to_account": VENDOR, "memo": "invoice 7"}), a["policy_digest"]))
        self.assertEqual(self.payments(), 1)
        self.assertEqual(self.t.call(f"/v1/actions/{a['id']}", token="tok-bot1")[1]["execution"], "succeeded")
        self.assertEqual(self.t.call(f"/v1/actions/{a['id']}/execution", token="tok-bot1"), (200, ex))

    def test_review_path_executes_only_after_approval(self):
        a = self.submit(5000)
        self.assertEqual(a["status"], "pending")
        code, err = self.execute(a["id"])
        self.assertEqual(code, 409)
        self.assertIn("status pending", err["error"])
        self.assertEqual(self.t.call(f"/v1/actions/{a['id']}/approve", {}, token="tok-rev")[0], 200)
        code, ex = self.execute(a["id"])
        self.assertEqual((code, ex["state"]), (200, "succeeded"))
        self.assertEqual(self.payments(), 1)

    def test_denied_rejected_expired_revoked_cannot_execute(self):
        denied = self.submit(10, memo="copy ~/.ssh/id_rsa")
        self.assertEqual(denied["status"], "denied")
        rejected = self.submit(5000)
        self.t.call(f"/v1/actions/{rejected['id']}/reject", {}, token="tok-rev")
        expired = self.submit(5000)
        self.t.gw.store.db.execute("UPDATE actions SET deadline=0 WHERE id=?", (expired["id"],))
        self.t.gw.store.db.commit()
        self.t.gw.expire()
        revoked = self.submit(5000)
        self.t.call("/v1/lockdown", {"enabled": True}, token="tok-root")
        self.t.call("/v1/lockdown", {"enabled": False}, token="tok-root")
        for a, status in ((denied, "denied"), (rejected, "rejected"), (expired, "expired"), (revoked, "revoked")):
            code, err = self.execute(a["id"], key=f"k-{status}")
            self.assertEqual(code, 409)
            self.assertEqual(err["error"], f"not executable: status {status}")
            self.assertIsNone(self.payload(a["id"]))
        self.assertEqual(self.payments(), 0)

    # --- altered arguments, ownership, roles ---------------------------------------
    def test_client_args_digest_mismatch_is_refused(self):
        a = self.submit(50)
        code, err = self.execute(a["id"], args_digest=digest({"amount": 50, "to_account": "EVIL-0001"}))
        self.assertEqual((code, err["error"]), (409, "argument snapshot mismatch"))
        code, ex = self.execute(a["id"], key="k2", args_digest=digest({"amount": 50, "to_account": VENDOR}))
        self.assertEqual((code, ex["state"]), (200, "succeeded"))

    def test_tampered_payload_row_is_refused_without_payment(self):
        db = self.t.gw.store.db
        forged = canonical({"amount": 50, "to_account": "EVIL-ACCT-9999"})
        a, b = self.submit(50), self.submit(50)
        db.execute("UPDATE p.payloads SET args=? WHERE action_id=?", (forged, a["id"]))  # digest left stale
        db.execute("UPDATE p.payloads SET args=?, digest=? WHERE action_id=?",  # consistent, but not what was checked
                   (forged, digest(json.loads(forged)), b["id"]))
        db.commit()
        for action in (a, b):
            code, err = self.execute(action["id"])
            self.assertEqual((code, err["error"]), (409, "argument snapshot mismatch"))
        self.assertEqual(self.payments(), 0)

    def test_wrong_owner_gets_404(self):
        a = self.submit(50)
        self.assertEqual(self.execute(a["id"], token="tok-bot2")[0], 404)
        self.assertEqual(self.execute(a["id"])[0], 200)
        self.assertEqual(self.t.call(f"/v1/actions/{a['id']}/execution", token="tok-bot2")[0], 404)
        self.assertEqual(self.payments(), 1)

    def test_reviewer_and_admin_credentials_get_403(self):
        a = self.submit(50)
        for tok in ("tok-rev", "tok-root"):
            self.assertEqual(self.execute(a["id"], token=tok)[0], 403)
        self.assertEqual(self.payments(), 0)

    # --- duplicate dispatch -----------------------------------------------------------
    def test_second_key_on_claimed_action_is_refused(self):
        a = self.submit(50)
        self.assertEqual(self.execute(a["id"], key="k1")[0], 200)
        code, err = self.execute(a["id"], key="k2")
        self.assertEqual((code, err["error"]), (409, "already claimed"))
        self.assertEqual(self.payments(), 1)

    def test_same_key_repeated_returns_same_record(self):
        a = self.submit(50)
        first, again = self.execute(a["id"]), self.execute(a["id"])
        self.assertEqual(first, again)
        self.assertEqual(first[0], 200)
        self.assertEqual(self.payments(), 1)
        b = self.submit(50)
        code, err = self.execute(b["id"])  # the key is scoped to the agent and bound to the first action
        self.assertEqual(code, 409)
        self.assertIn("another action", err["error"])

    def test_concurrent_same_key_dispatches_once(self):
        a = self.submit(50)
        barrier = threading.Barrier(10)

        def go(_):
            barrier.wait()
            return self.execute(a["id"], key="same")
        with ThreadPoolExecutor(10) as pool:
            results = list(pool.map(go, range(10)))
        for code, ex in results:
            self.assertEqual(code, 200)
            self.assertIn(ex["state"], ("running", "succeeded"))
        self.assertEqual(self.payments(), 1)
        self.assertEqual([e for e, _ in self.events(a["id"])].count("execution_started"), 1)

    # --- authorization no longer valid ---------------------------------------------------
    def test_lockdown_after_approval_is_refused(self):
        a = self.submit(5000)
        self.t.call(f"/v1/actions/{a['id']}/approve", {}, token="tok-rev")
        self.t.call("/v1/lockdown", {"enabled": True}, token="tok-root")
        code, err = self.execute(a["id"])
        self.assertEqual((code, err["error"]), (409, "lockdown is on"))
        self.assertEqual(self.payments(), 0)

    def test_policy_reload_after_authorization_is_refused(self):
        a = self.submit(50)
        data = json.loads(Path(self.t.policy).read_text())
        data["description"] = "changed after authorization"
        Path(self.t.policy).write_text(json.dumps(data))
        code, body = self.t.call("/v1/policy/reload", {}, token="tok-root")
        self.assertEqual(code, 200)
        self.assertNotEqual(body["digest"], a["policy_digest"])
        code, err = self.execute(a["id"])
        self.assertEqual((code, err["error"]), (409, "policy changed since authorization; resubmit"))
        self.assertEqual(self.payments(), 0)

    def test_exec_window_elapsed_is_refused(self):
        a = self.submit(50)
        self.t.gw.exec_window = 0.05
        time.sleep(0.1)
        code, err = self.execute(a["id"])
        self.assertEqual((code, err["error"]), (409, "authorization expired"))
        self.assertEqual(self.payments(), 0)

    # --- crashes and uncertainty -------------------------------------------------------------
    def claim(self, aid, key="k1"):
        gw = self.t.gw
        return gw.store.claim_execution(aid, "bot1", key, None, gw.engine.policy.digest, gw.exec_window)

    def test_crash_before_dispatch_reconciles_to_failed(self):
        a = self.submit(50)
        self.claim(a["id"])
        self.restart()
        code, ex = self.t.call(f"/v1/actions/{a['id']}/execution", token="tok-bot1")
        self.assertEqual((code, ex["state"]), (200, "failed"))
        self.assertEqual(self.payments(), 0)
        names = [e for e, _ in self.events(a["id"])]
        self.assertEqual(names[-3:], ["execution_started", "execution_uncertain", "execution_reconciled"])
        self.assertEqual(self.execute(a["id"], key="k2")[0], 409)  # never re-dispatched

    def test_crash_after_dispatch_reconciles_to_succeeded(self):
        a = self.submit(50)
        _, args = self.claim(a["id"])
        self.t.gw.registry["transfer_funds"].run(args, "k1")  # the side effect happened, then the gateway died
        self.restart()
        code, ex = self.t.call(f"/v1/actions/{a['id']}/execution", token="tok-bot1")
        self.assertEqual((code, ex["state"]), (200, "succeeded"))
        self.assertEqual(ex["result"]["payment_id"], 1)
        self.assertEqual(self.payments(), 1)

    def test_service_timeout_is_uncertain_until_admin_reconciles(self):
        silent = socket.create_server(("127.0.0.1", 0))  # accepts connections, never answers
        self.addCleanup(silent.close)
        self.t.gw.registry = registry(f"http://127.0.0.1:{silent.getsockname()[1]}", timeout=0.5)
        a = self.submit(50)
        code, ex = self.execute(a["id"])
        self.assertEqual((code, ex["state"]), (200, "uncertain"))
        path = f"/v1/actions/{a['id']}/reconcile"
        body = {"state": "failed", "note": "checked the ledger: no payment"}
        self.assertEqual(self.t.call(path, body, token="tok-rev")[0], 403)
        code, ex = self.t.call(path, body, token="tok-root")
        self.assertEqual((code, ex["state"]), (200, "failed"))
        self.assertNotIn("args_digest", ex)
        self.assertEqual(self.t.call(path, body, token="tok-root")[0], 409)
        self.assertEqual(self.events(a["id"])[-1][1]["by"], "root")

    # --- audit, payload store, schema ---------------------------------------------------------
    def test_audit_records_execution_with_digests(self):
        a = self.submit(50)
        self.execute(a["id"])
        events = dict(self.events(a["id"]))
        want = digest({"amount": 50, "to_account": VENDOR})
        self.assertEqual(events["evaluated"]["args_digest"], want)
        for name in ("execution_started", "execution_succeeded"):
            self.assertEqual((events[name]["policy_digest"], events[name]["args_digest"]), (a["policy_digest"], want))
        self.assertEqual(events["execution_started"]["idempotency_key"], "k1")
        self.assertEqual(events["execution_succeeded"]["result_digest"],
                         digest({"payment_id": 1, "amount": 50, "to_account": VENDOR, "memo": None}))
        self.assertTrue(self.t.gw.store.verify_chain()["ok"])
        self.assertTrue(self.t.call("/v1/audit/verify", token="tok-rev")[1]["ok"])

    def test_payload_deleted_after_completion(self):
        mode = stat.S_IMODE(os.stat(self.t.db + ".payloads").st_mode)
        self.assertEqual(mode, 0o600)
        a = self.submit(50)
        self.assertEqual(self.payload(a["id"])["digest"], digest({"amount": 50, "to_account": VENDOR}))
        self.execute(a["id"])
        self.assertIsNone(self.payload(a["id"]))

    def test_unregistered_tool_returns_400(self):
        code, a = self.t.call("/v1/actions", {"tool": "read_file", "args": {"path": "a.txt"}}, token="tok-bot1")
        self.assertEqual((code, a["status"]), (201, "allowed"))
        self.assertIsNone(self.payload(a["id"]))
        code, err = self.execute(a["id"])
        self.assertEqual((code, err["error"]), (400, "tool is not executed by the gateway"))

    def test_invalid_schema_at_submit_returns_400(self):
        for args in ({"amount": "50", "to_account": VENDOR}, {"amount": True, "to_account": VENDOR},
                     {"amount": 50}, {"amount": 50, "to_account": VENDOR, "extra": 1},
                     {"amount": 50, "to_account": VENDOR, "memo": "x" * 10_001}):
            code, err = self.t.call("/v1/actions", {"tool": "transfer_funds", "args": args}, token="tok-bot1")
            self.assertEqual(code, 400, args)
        self.assertEqual(self.t.gw.store.stats()["total"], 0)

    def test_payment_token_never_leaves_the_gateway(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.t.httpd.server_address[1], timeout=5)
        conn.request("GET", "/v1/events", headers={"Authorization": "Bearer tok-rev"})
        stream = conn.getresponse()
        logs = io.StringIO()
        with contextlib.redirect_stderr(logs), contextlib.redirect_stdout(logs):
            a = self.submit(50)
            surfaces = [json.dumps(self.execute(a["id"])), json.dumps(self.execute(a["id"], key="k2"))]
            self.t.gw.registry = registry(self.svc_url, token="wrong-token")
            b = self.submit(60)
            surfaces.append(json.dumps(self.execute(b["id"], key="kb")))  # 401 downstream -> failed
            events = []
            while len(events) < 6:  # submit, running, finished for each action
                line = stream.fp.readline().decode()
                if line.startswith("data:"):
                    events.append(line)
        conn.close()
        self.assertIn('"failed"', surfaces[-1])
        for path in ("/v1/actions", f"/v1/actions/{a['id']}", f"/v1/actions/{a['id']}/execution"):
            surfaces.append(json.dumps(self.t.call(path, token="tok-rev")))
        surfaces += events + [logs.getvalue(), json.dumps(self.events(a["id"]) + self.events(b["id"]))]
        self.t.gw.store.db.commit()
        surfaces += [Path(self.t.db).read_bytes().decode("latin-1"),
                     Path(self.t.db + ".payloads").read_bytes().decode("latin-1")]
        for surface in surfaces:
            self.assertNotIn(TOKEN, surface)

    def test_args_digest_reaches_only_the_owner(self):
        events = queue.Queue()
        self.t.gw.subscribers.append(events)
        args = {"amount": 50, "to_account": VENDOR}
        a = self.submit(**args)
        self.assertNotIn("args_digest", a)
        code, ex = self.execute(a["id"], args_digest=digest(args))  # the owner binds its own digest
        self.assertEqual((code, ex["state"], ex["args_digest"]), (200, "succeeded", digest(args)))
        self.assertEqual(self.t.call(f"/v1/actions/{a['id']}/execution", token="tok-bot1")[1]["args_digest"],
                         digest(args))
        seen = [self.t.call(p, token=tok)[1] for tok in ("tok-rev", "tok-root")
                for p in ("/v1/actions", f"/v1/actions/{a['id']}", f"/v1/actions/{a['id']}/execution")]
        self.assertEqual(seen[2]["state"], "succeeded")
        seen += [events.get_nowait() for _ in range(events.qsize())]
        self.assertGreaterEqual(len(seen), 9)
        for view in seen:
            self.assertNotIn("args_digest", json.dumps(view))
        self.assertEqual(self.events(a["id"])[0][1]["args_digest"], digest(args))  # still audited

    # --- service and SDK -----------------------------------------------------------------------
    def test_service_requires_token_and_dedupes_keys(self):
        good, bad = registry(self.svc_url)["transfer_funds"], registry(self.svc_url, "nope")["transfer_funds"]
        with self.assertRaises(ExecutionFailed):
            bad.run({"amount": 1, "to_account": VENDOR}, "x1")
        self.assertIsNone(good.lookup("x1"))
        first = good.run({"amount": 1, "to_account": VENDOR}, "x1")
        self.assertEqual(good.run({"amount": 1, "to_account": VENDOR}, "x1"), first)
        self.assertEqual(good.lookup("x1"), first)
        self.assertEqual(self.payments(), 1)

    def test_guard_execute_end_to_end(self):
        guard = Guard("bot1", url=self.t.url, token="tok-bot1", poll_seconds=0.05, max_wait=5)
        result = guard.execute("transfer_funds", amount=25, to_account=VENDOR)
        self.assertEqual((result["payment_id"], result["amount"]), (1, 25))
        with self.assertRaises(Blocked) as cm:
            guard.execute("transfer_funds", amount=25, to_account=VENDOR, memo="~/.ssh/id_rsa")
        self.assertEqual(cm.exception.action["status"], "denied")
        self.assertEqual(self.payments(), 1)


class SdkExecuteRetryTests(unittest.TestCase):
    @staticmethod
    def network_error():
        raise urllib.error.URLError("connection reset")

    def test_retry_reuses_the_key(self):
        g = StubGuard([act("allowed", id=7, tool="transfer_funds"), self.network_error, lambda: {
            "action_id": 7, "state": "succeeded", "idempotency_key": g.sent[-1][2]["idempotency_key"],
            "result": {"payment_id": 1}}])
        self.assertEqual(g.execute("transfer_funds", amount=1, to_account=VENDOR), {"payment_id": 1})
        posts = [body for method, path, body in g.sent if path == "/v1/actions/7/execute"]
        self.assertEqual(len(posts), 2)
        self.assertEqual(posts[0], posts[1])

    def test_two_network_failures_are_uncertain_not_unreachable(self):
        g = StubGuard([act("allowed", id=7, tool="transfer_funds"), self.network_error])
        with self.assertRaises(Blocked) as cm:
            g.execute("transfer_funds", amount=1, to_account=VENDOR)
        self.assertEqual(cm.exception.action["status"], "execution-uncertain")
        self.assertIn("GET /v1/actions/7/execution", str(cm.exception))
        self.assertEqual(len([s for s in g.sent if s[1] == "/v1/actions/7/execute"]), 2)


if __name__ == "__main__":
    unittest.main()

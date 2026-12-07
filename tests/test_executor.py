"""Gateway-owned executor (#9): end to end against the local test payments service."""
import contextlib
import dataclasses
import http.client
import io
import json
import os
import queue
import socket
import sqlite3
import stat
import threading
import time
import unittest
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from actionguard import Blocked, Guard, server, testservice
from actionguard.executor import ExecutionFailed, ExecutionUncertain, canonical, digest, payment_tool
from actionguard.server import PAYLOAD_RETENTION
from test_hardening import StubGuard, TempGateway, act

TOKEN = "pay-tok-7f3c9a1e5b2d"  # the downstream credential: must never leave the gateway
VENDOR = "ACME-VENDOR-0001"


def registry(url, token=TOKEN, timeout=2.0):
    tool = payment_tool(url, token, timeout)
    return {tool.name: tool}


class Canned(BaseHTTPRequestHandler):
    """Answers every request with the server's fixed (status, raw body)."""

    def log_message(self, *a):
        pass

    def _answer(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        status, raw = self.server.answer
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_POST = _answer


def canned_service(test, status, raw):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Canned)
    srv.answer = (status, raw)
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    test.addCleanup(srv.server_close)
    test.addCleanup(srv.shutdown)
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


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

    def test_exec_window_for_approved_actions_counts_from_approval(self):
        db = self.t.gw.store.db
        fresh, stale = self.submit(5000), self.submit(5000)
        db.execute("UPDATE actions SET ts = ts - 1000")  # submitted long ago...
        db.commit()
        for a in (fresh, stale):
            self.t.call(f"/v1/actions/{a['id']}/approve", {}, token="tok-rev")
        db.execute("UPDATE actions SET decided_at = decided_at - 1000 WHERE id=?", (stale["id"],))
        db.commit()
        self.assertEqual(self.execute(fresh["id"], key="k1")[1]["state"], "succeeded")  # ...approved just now
        code, err = self.execute(stale["id"], key="k2")
        self.assertEqual((code, err["error"]), (409, "authorization expired"))
        self.assertEqual(self.payments(), 1)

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
        _, args = self.claim(a["id"], "order:42")  # ':' is URL-quoted on the lookup path
        self.t.gw.registry["transfer_funds"].run(args, "order:42")  # the side effect happened, then the gateway died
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

    def test_non_finite_result_is_uncertain_not_stuck_running(self):
        _, url = canned_service(self, 201, b'{"payment_id": NaN}')
        self.t.gw.registry = registry(url)
        a = self.submit(50)
        self.assertEqual(self.execute(a["id"])[1]["state"], "uncertain")
        real = registry(self.svc_url)["transfer_funds"]
        self.t.gw.registry = {real.name: dataclasses.replace(real, run=lambda args, key: {"x": float("inf")})}
        b = self.submit(50)
        self.assertEqual(self.execute(b["id"], key="k2")[1]["state"], "uncertain")
        self.assertTrue(self.t.gw.store.verify_chain()["ok"])

    def test_startup_survives_a_bad_lookup(self):
        bad, good = self.submit(50), self.submit(60)
        self.claim(bad["id"], "k1")
        _, args = self.claim(good["id"], "k2")
        self.t.gw.registry["transfer_funds"].run(args, "k2")
        real = registry(self.svc_url)["transfer_funds"]
        self.t.options["registry"] = {real.name: dataclasses.replace(
            real, lookup=lambda key: {"x": float("nan")} if key == "k1" else real.lookup(key))}
        self.restart()
        state = {a["id"]: self.t.gw.store.execution(a["id"])["state"] for a in (bad, good)}
        self.assertEqual(state, {bad["id"]: "uncertain", good["id"]: "succeeded"})

    def test_unrecorded_outcome_is_logged_without_secrets(self):
        a = self.submit(50)
        logs = io.StringIO()
        with mock.patch.object(self.t.gw.store, "finish_execution", side_effect=sqlite3.OperationalError("locked")), \
                contextlib.redirect_stderr(logs), self.assertRaises(sqlite3.OperationalError):
            self.t.gw.execute(a["id"], "bot1", "k1")
        self.assertIn(f"action {a['id']}: outcome 'succeeded' not recorded (OperationalError)", logs.getvalue())
        self.assertNotIn(TOKEN, logs.getvalue())
        self.assertNotIn(VENDOR, logs.getvalue())
        self.assertEqual(self.t.gw.store.execution(a["id"])["state"], "running")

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

    def test_old_payloads_are_purged(self):
        old, new = self.submit(50), self.submit(60)
        self.t.gw.store.db.execute("UPDATE p.payloads SET created = created - ? WHERE action_id=?",
                                   (PAYLOAD_RETENTION + 1, old["id"]))
        self.t.gw.store.db.commit()
        deadline = time.monotonic() + 3
        while self.payload(old["id"]) and time.monotonic() < deadline:
            time.sleep(0.02)  # the background worker runs every 0.05 s here
        self.assertIsNone(self.payload(old["id"]))
        self.assertIsNotNone(self.payload(new["id"]))
        self.assertEqual(self.execute(old["id"])[1]["error"], "argument snapshot mismatch")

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

    def test_adapter_classifies_by_status_first(self):
        srv, url = canned_service(self, 402, b"payment required")
        svc = registry(url, timeout=1)["transfer_funds"]
        args = {"amount": 1, "to_account": VENDOR}
        with self.assertRaises(ExecutionFailed):
            svc.run(args, "c1")
        srv.answer = (404, b"no such payment")
        self.assertIsNone(svc.lookup("c1"))
        for status, raw in ((201, b'{"payment_id": NaN}'), (201, b'{"payment_id": 1e999}'), (503, b"down"),
                            (201, b"not json")):
            srv.answer = (status, raw)
            with self.assertRaises(ExecutionUncertain):
                svc.run(args, "c1")
        srv.answer = (200, b'{"payment_id": Infinity}')
        with self.assertRaises(ExecutionUncertain):
            svc.lookup("c1")

    def test_malformed_token_fails_without_sending_or_leaking(self):
        bad = "pay-tok-bad\r\nX-Evil: 1"
        self.t.gw.registry = registry(self.svc_url, token=bad)
        a = self.submit(50)
        code, ex = self.execute(a["id"])
        self.assertEqual((code, ex["state"]), (200, "failed"))  # definitely not sent: not uncertain
        self.assertNotIn("pay-tok-bad", json.dumps(ex) + json.dumps(self.events(a["id"])))
        self.assertEqual(self.payments(), 0)
        for token in (bad, " " + TOKEN, TOKEN + "\n"):
            with mock.patch.dict(os.environ, {"ACTIONGUARD_PAYMENT_TOKEN": token}), \
                    self.assertRaises(SystemExit) as cm:
                server.main(["--demo", "--payment-service", self.svc_url, "--db", self.t.db + ".x"])
            self.assertNotIn(token.strip(), str(cm.exception.code))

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

    @staticmethod
    def bad_gateway():
        raise urllib.error.HTTPError("http://x", 502, "Bad Gateway", {}, io.BytesIO(b"{}"))

    @staticmethod
    def running(g):
        def answer():
            key = next(b for _, p, b in g.sent if p.endswith("/execute"))["idempotency_key"]
            return {"action_id": 7, "state": "running", "idempotency_key": key}
        return answer

    def assert_uncertain(self, g, words):
        with self.assertRaises(Blocked) as cm:
            g.execute("transfer_funds", amount=1, to_account=VENDOR)
        self.assertEqual(cm.exception.action["status"], "execution-uncertain")
        self.assertIn(words, str(cm.exception))
        self.assertIn("GET /v1/actions/7/execution", str(cm.exception))

    def test_5xx_on_execute_is_uncertain(self):
        g = StubGuard([act("allowed", id=7, tool="transfer_funds"), self.bad_gateway])
        self.assert_uncertain(g, "may have executed action 7")

    def test_lost_gateway_while_running_is_uncertain(self):
        g = StubGuard([])
        g.responses = [act("allowed", id=7, tool="transfer_funds"), self.running(g), self.network_error]
        self.assert_uncertain(g, "lost the gateway while action 7 was running")

    def test_cancel_stops_the_execution_poll(self):
        g = StubGuard([])
        g.responses = [act("allowed", id=7, tool="transfer_funds"), self.running(g)]
        threading.Timer(0.1, g.cancel).start()
        with self.assertRaises(Blocked) as cm:
            g.execute("transfer_funds", amount=1, to_account=VENDOR)
        self.assertEqual(cm.exception.action["status"], "cancelled")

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

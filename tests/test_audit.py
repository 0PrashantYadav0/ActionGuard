"""Authenticated audit records, external checkpoints and reconciliation (#11)."""
import contextlib
import io
import json
import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from actionguard import audit, server
from actionguard.executor import canonical, digest
from actionguard.store import GENESIS, Store, _hash
from test_hardening import TempGateway

ROOT = Path(__file__).resolve().parent.parent
K1 = {"current": "k1", "keys": {"k1": "11" * 32}}
K12 = {"current": "k2", "keys": {"k1": "11" * 32, "k2": "22" * 32}}
VERDICT = {"decision": "deny", "risk": 90, "reasons": ["deny-x"], "policy_digest": "p" * 64}


def forge(db, start=1, v=None):
    """A database-only attacker: recompute every unkeyed SHA-256 from record #start onward, re-linking
    the chain. v=1 also rewrites those records as legacy (downgrade)."""
    con = sqlite3.connect(db)
    row = con.execute("SELECT hash FROM audit WHERE seq < ? ORDER BY seq DESC LIMIT 1", (start,)).fetchone()
    prev = row[0] if row else GENESIS
    for seq, ts, aid, ev, data in con.execute(
            "SELECT seq, ts, action_id, event, data FROM audit WHERE seq >= ? ORDER BY seq", (start,)).fetchall():
        h = _hash(prev, ts, aid, ev, data)
        con.execute("UPDATE audit SET prev_hash=?, hash=? WHERE seq=?", (prev, h, seq))
        if v == 1:
            con.execute("UPDATE audit SET v=1, key_id=NULL WHERE seq=?", (seq,))
        prev = h
    con.commit()
    con.close()


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "a.db")

    def tearDown(self):
        self.tmp.cleanup()

    def store(self, keys=K1):
        s = Store(self.db, audit_keys=keys)
        self.addCleanup(s.close)
        return s

    def sql(self, q, *params):
        con = sqlite3.connect(self.db)
        con.execute(q, params)
        con.commit()
        con.close()

    def fill(self, s, n=3):
        for i in range(n):
            s.record("bot", "read_file", {"path": f"f{i}"}, VERDICT, 60)

    def test_keyed_records_verify(self):
        s = self.store()
        self.fill(s)
        v = s.verify_chain()
        self.assertTrue(v["ok"], v)
        self.assertEqual((v["checked"], v["authenticated"], v["legacy"], v["head_seq"]), (3, 3, 0, 3))
        self.assertEqual(v["checkpoint"], "not_supplied")
        self.assertEqual(v["reconciliation"], {"ok": True, "mismatches": []})
        self.assertIn("3 records authenticated with HMAC", v["guarantee"])

    def test_edited_payload_with_recomputed_hashes_fails(self):
        s = self.store()
        self.fill(s)
        self.sql("UPDATE audit SET data = replace(data, '\"deny\"', '\"allow\"') WHERE seq = 2")
        self.sql("UPDATE actions SET status = 'allowed', decision = 'allow' WHERE id = 2")
        forge(self.db)  # every hash recomputed and re-linked from genesis
        v = s.verify_chain()
        self.assertFalse(v["ok"])
        self.assertEqual(v["broken_at"], 1)
        self.assertIn("MAC mismatch", v["reason"])

    def test_downgrade_to_recomputed_legacy_fails(self):
        s = self.store()
        self.fill(s)
        self.sql("UPDATE audit SET data = replace(data, '\"deny\"', '\"allow\"') WHERE seq = 2")
        self.sql("UPDATE actions SET status = 'allowed', decision = 'allow' WHERE id = 2")
        forge(self.db, start=2, v=1)
        v = s.verify_chain()
        self.assertFalse(v["ok"])
        self.assertEqual(v["broken_at"], 2)
        self.assertIn("downgrade", v["reason"])

    def test_full_downgrade_reads_as_legacy_and_a_checkpoint_catches_it(self):
        s = self.store()
        self.fill(s)
        cp = s.checkpoint()
        forge(self.db, v=1)  # every record rewritten as legacy: no authenticated record is left to anchor on
        v = s.verify_chain()
        self.assertTrue(v["ok"])
        self.assertEqual((v["authenticated"], v["legacy"]), (0, 3))
        self.assertIn("0 records authenticated", v["guarantee"])
        self.assertIn("only hash-chained", v["guarantee"])
        v = s.verify_chain(checkpoint=cp)
        self.assertFalse(v["ok"])
        self.assertEqual(v["checkpoint"], "mismatch")

    def test_tail_deletion_relative_to_checkpoint_is_detected(self):
        s = self.store()
        self.fill(s)
        cp = s.checkpoint()
        self.assertEqual((cp["version"], cp["seq"], cp["key_id"]), (2, 3, "k1"))
        s.log_event("later", {})
        v = s.verify_chain(checkpoint=cp)
        self.assertTrue(v["ok"], v)
        self.assertEqual(v["checkpoint"], "ok")
        self.assertIn("checkpoint at record #3 matches", v["guarantee"])
        self.sql("DELETE FROM audit WHERE seq >= 3")
        self.sql("DELETE FROM actions WHERE id = 3")  # the attacker keeps the tables consistent
        v = s.verify_chain(checkpoint=cp)
        self.assertFalse(v["ok"])
        self.assertEqual(v["checkpoint"], "mismatch")
        self.assertEqual(v["reason"], "records covered by the checkpoint are missing or changed")

    def test_tail_deletion_without_checkpoint_is_reported_as_undetectable(self):
        s = self.store()
        self.fill(s)
        self.sql("DELETE FROM audit WHERE seq = 3")
        self.sql("DELETE FROM actions WHERE id = 3")
        v = s.verify_chain()
        self.assertTrue(v["ok"], v)
        self.assertEqual(v["checkpoint"], "not_supplied")
        self.assertIn("no checkpoint supplied, so deletion of the newest records cannot be detected", v["guarantee"])

    def test_checkpoint_with_bad_mac_is_invalid(self):
        s = self.store()
        self.fill(s)
        cp = s.checkpoint()
        for bad in ({**cp, "mac": "0" * 64}, {**cp, "seq": 2}, {**cp, "key_id": "k9"}, {**cp, "mac": "é"},
                    {"seq": 1}, [1, 2], "x", {**cp, "version": 1}):
            with self.subTest(bad=bad):
                v = s.verify_chain(checkpoint=bad)
                self.assertFalse(v["ok"])
                self.assertEqual(v["checkpoint"], "invalid")
        self.assertEqual(s.verify_chain(checkpoint=cp)["checkpoint"], "ok")

    def test_empty_ledger_checkpoint(self):
        s = self.store()
        self.assertEqual(s.verify_chain(checkpoint=s.checkpoint())["checkpoint"], "ok")

    def test_changing_only_action_status_fails_reconciliation(self):
        s = self.store()
        self.fill(s)
        self.sql("UPDATE actions SET status = 'approved' WHERE id = 2")
        v = s.verify_chain()
        self.assertFalse(v["ok"])
        self.assertNotIn("broken_at", v)
        self.assertEqual(v["reconciliation"]["mismatches"],
                         [{"action_id": 2, "field": "status", "ledger": "denied", "table": "approved"}])
        self.assertIn("1 action or execution rows disagree", v["reason"])

    def test_changing_only_execution_state_fails_reconciliation(self):
        s = self.store()
        args = {"amount": 5, "to_account": "ACME"}
        aid = s.record("bot", "transfer_funds", args, {**VERDICT, "decision": "allow"}, 60,
                       digest(args), canonical(args))["id"]
        s.claim_execution(aid, "bot", "key-1", None, VERDICT["policy_digest"], 300)
        s.finish_execution(aid, "running", "uncertain", "execution_uncertain", {})
        s.finish_execution(aid, "uncertain", "failed", "execution_reconciled", {"by": "root", "state": "failed"})
        self.assertTrue(s.verify_chain()["ok"])
        self.sql("UPDATE executions SET state = 'succeeded'")
        v = s.verify_chain()
        self.assertFalse(v["ok"])
        self.assertEqual(v["reconciliation"]["mismatches"],
                         [{"action_id": aid, "field": "execution", "ledger": "failed", "table": "succeeded"}])

    def test_key_rotation(self):
        s = Store(self.db, audit_keys=K1)
        self.fill(s, 2)
        s.close()
        s = self.store(K12)
        self.fill(s, 2)
        key_ids = [r[0] for r in s.db.execute("SELECT key_id FROM audit ORDER BY seq")]
        self.assertEqual(key_ids, ["k1", "k1", "k2", "k2"])
        v = s.verify_chain()
        self.assertTrue(v["ok"], v)
        self.assertEqual(v["authenticated"], 4)
        v = s.verify_chain(keys={"current": "k2", "keys": {"k2": K12["keys"]["k2"]}})
        self.assertFalse(v["ok"])
        self.assertEqual(v["broken_at"], 1)
        self.assertIn("unknown key id 'k1'", v["reason"])

    def test_wrong_key_fails(self):
        s = self.store()
        self.fill(s)
        v = s.verify_chain(keys={"current": "k1", "keys": {"k1": "33" * 32}})
        self.assertFalse(v["ok"])
        self.assertIn("MAC mismatch", v["reason"])
        v = s.verify_chain(keys={})  # no keys at all
        self.assertFalse(v["ok"])
        self.assertIn("unknown key id", v["reason"])

    def test_legacy_database_migrates_and_reports_counts(self):
        con = sqlite3.connect(self.db)  # a ledger from before #11: no v / key_id columns
        con.execute("CREATE TABLE audit (seq INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, action_id INTEGER, "
                    "event TEXT NOT NULL, data TEXT NOT NULL, prev_hash TEXT NOT NULL, hash TEXT NOT NULL)")
        prev = GENESIS
        for i in range(3):
            data = json.dumps({"by": "root"})
            h = _hash(prev, 1000.0 + i, None, "policy_reloaded", data)
            con.execute("INSERT INTO audit (ts, action_id, event, data, prev_hash, hash) VALUES (?,?,?,?,?,?)",
                        (1000.0 + i, None, "policy_reloaded", data, prev, h))
            prev = h
        con.commit()
        con.close()
        s = self.store(None)
        self.assertTrue(s.verify_chain()["ok"])
        s.close()
        s = self.store(K1)  # keys enabled later
        s.log_event("principals_reloaded", {"by": "root"})
        s.log_event("principals_reloaded", {"by": "root"})
        v = s.verify_chain()
        self.assertTrue(v["ok"], v)
        self.assertEqual((v["checked"], v["authenticated"], v["legacy"]), (5, 2, 3))
        self.assertIn("2 records authenticated with HMAC; 3 legacy records only hash-chained", v["guarantee"])

    def test_keyless_reopen_of_a_keyed_ledger_is_refused(self):
        s = Store(self.db, audit_keys=K1)
        s.log_event("policy_reloaded", {"by": "root"})
        s.close()
        with self.assertRaisesRegex(ValueError, "holds HMAC-authenticated records but no audit key"):
            Store(self.db)
        s = self.store(K1)  # nothing was written in between: the ledger still verifies
        s.log_event("policy_reloaded", {"by": "root"})
        self.assertTrue(s.verify_chain()["ok"])

    def test_regenerated_or_incomplete_key_file_is_refused(self):
        s = Store(self.db, audit_keys=K12)
        s.log_event("policy_reloaded", {"by": "root"})
        s.close()
        k1 = {"current": "k1", "keys": {"k1": K12["keys"]["k1"]}}  # k2 signed records but is missing
        regenerated = {"current": "k2", "keys": {"k1": K12["keys"]["k1"], "k2": "33" * 32}}  # same id, new bytes
        for keys in (k1, regenerated):
            with self.subTest(keys=keys["current"]), self.assertRaisesRegex(ValueError, "audit key does not match"):
                Store(self.db, audit_keys=keys)
        self.assertEqual(len(self.store(K12).verify_chain()["head"]), 64)  # the right file still opens
        unchecked = Store(self.db, audit_keys=regenerated, check_key=False)  # offline verify: reports, not refuses
        self.addCleanup(unchecked.close)
        self.assertFalse(unchecked.verify_chain()["ok"])

    def test_changed_newest_record_is_refused_at_open(self):
        s = Store(self.db, audit_keys=K1)
        self.fill(s, 2)
        s.close()
        self.sql("UPDATE audit SET data = replace(data, '\"deny\"', '\"allow\"') WHERE seq = 2")
        with self.assertRaisesRegex(ValueError, "audit key does not match"):
            Store(self.db, audit_keys=K1)
        with contextlib.redirect_stdout(io.StringIO()) as out:  # offline verify still says which record
            self.assertEqual(audit.main(["verify", "--db", self.db, "--audit-key-file", self.keyfile(K1)]), 1)
        self.assertIn("record #2: MAC mismatch", out.getvalue())
        with self.assertRaises(SystemExit) as cm:
            audit.main(["checkpoint", "--db", self.db, "--audit-key-file", self.keyfile(K1)])
        self.assertIn("audit key does not match", str(cm.exception.code))

    def keyfile(self, keys):
        path = Path(self.tmp.name) / "k.json"
        path.write_text(json.dumps(keys))
        return str(path)

    def test_upgraded_database_becomes_owner_only(self):
        sqlite3.connect(self.db).close()
        os.chmod(self.db, 0o644)
        self.store(None)
        self.assertEqual(stat.S_IMODE(os.stat(self.db).st_mode), 0o600)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root ignores file modes")
    def test_cli_on_a_read_only_copy_fails_cleanly(self):
        self.store(None).log_event("policy_reloaded", {"by": "root"})
        ro = Path(self.tmp.name) / "ro"
        ro.mkdir()
        Path(self.db).rename(ro / "a.db")
        ro.chmod(0o555)
        try:
            r = subprocess.run([sys.executable, "-m", "actionguard.audit", "verify", "--db", str(ro / "a.db")],
                               capture_output=True, text=True, cwd=ROOT)
        finally:
            ro.chmod(0o755)
        self.assertEqual(r.returncode, 1)
        self.assertIn("cannot open", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_demo_refuses_a_new_key_for_a_keyed_ledger(self):
        key = f"{self.db}.auditkey"
        audit.gen_key(key)
        s = Store(self.db, audit_keys=audit.load_keys(key))
        s.log_event("policy_reloaded", {"by": "root"})
        s.close()
        os.remove(key)
        umask = os.umask(0o022)  # main() sets a private umask; keep it from leaking into other tests
        self.addCleanup(os.umask, umask)
        with self.assertRaises(SystemExit) as cm:
            server.main(["--demo", "--db", self.db, "--port", "0"])
        self.assertIn("holds HMAC-authenticated records", str(cm.exception.code))
        self.assertFalse(os.path.exists(key))  # no fresh key was generated

    def test_checkpoint_needs_a_key(self):
        with self.assertRaisesRegex(Exception, "audit key not configured"):
            self.store(None).checkpoint()

    def test_keys_never_reach_the_database(self):
        s = self.store(K12)
        self.fill(s)
        s.checkpoint()
        s.close()
        raw = Path(self.db).read_bytes()
        for k in K12["keys"].values():
            self.assertNotIn(k.encode(), raw)
            self.assertNotIn(bytes.fromhex(k), raw)

    def test_tamper_demo_is_still_detected(self):
        s = self.store()
        self.fill(s)
        s.close()
        subprocess.run([sys.executable, str(ROOT / "demo" / "tamper.py"), self.db], check=True, capture_output=True)
        v = self.store().verify_chain()
        self.assertFalse(v["ok"])
        self.assertEqual(v["broken_at"], 1)


class KeyFileTests(unittest.TestCase):
    def test_generate_and_rotate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "g.auditkey")
            self.assertEqual(audit.gen_key(path), "k1")
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            first = audit.load_keys(path)
            self.assertEqual(audit.gen_key(path), "k2")
            second = audit.load_keys(path)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            self.assertEqual(second["current"], "k2")
            self.assertEqual(second["keys"]["k1"], first["keys"]["k1"])
            self.assertEqual(len(second["keys"]["k2"]), 64)
            self.assertFalse(os.path.exists(path + ".tmp"))

    def test_key_file_write_is_exclusive_private_and_durable(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, victim = str(Path(tmp) / "g.auditkey"), Path(tmp) / "victim"
            victim.write_text("untouched")
            os.symlink(victim, path + ".tmp")  # planted at the temp path: must not be written through
            umask = os.umask(0)
            self.addCleanup(os.umask, umask)
            calls, real_fsync, real_replace = [], os.fsync, os.replace
            with mock.patch("os.fsync", side_effect=lambda fd: calls.append("fsync") or real_fsync(fd)), \
                    mock.patch("os.replace", side_effect=lambda *a: calls.append("replace") or real_replace(*a)):
                audit.gen_key(path)
            self.assertEqual(calls, ["fsync", "replace", "fsync"])  # file synced before the rename, then the dir
            self.assertEqual(victim.read_text(), "untouched")
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            before = Path(path).read_text()
            with mock.patch("os.replace", side_effect=OSError("crash during rotation")), \
                    self.assertRaises(OSError):
                audit.gen_key(path)
            self.assertEqual(Path(path).read_text(), before)  # the old key file survives intact
            self.assertEqual(audit.gen_key(path), "k2")  # and the leftover temp file does not block a retry

    def test_bad_key_file_is_rejected_without_quoting_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.auditkey"
            for bad in ({"current": "k1", "keys": {"k1": "secret-not-hex"}}, {"current": "k9", "keys": {}}, [1]):
                path.write_text(json.dumps(bad))
                with self.subTest(bad=bad), self.assertRaises(ValueError) as cm:
                    audit.load_keys(str(path))
                self.assertNotIn("secret-not-hex", str(cm.exception))


class CliTests(unittest.TestCase):
    def test_checkpoint_and_verify_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            db, key, cpf = (str(Path(tmp) / n) for n in ("c.db", "c.auditkey", "cp.json"))
            audit.gen_key(key)
            s = Store(db, audit_keys=audit.load_keys(key))
            s.log_event("policy_reloaded", {"by": "root"})
            s.close()
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(audit.main(["checkpoint", "--db", db, "--audit-key-file", key]), 0)
            Path(cpf).write_text(out.getvalue())
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(audit.main(["verify", "--db", db, "--audit-key-file", key, "--checkpoint", cpf]), 0)
            self.assertEqual(json.loads(out.getvalue())["checkpoint"], "ok")
            con = sqlite3.connect(db)
            con.execute("DELETE FROM audit")
            con.commit()
            con.close()
            r = subprocess.run([sys.executable, "-m", "actionguard.audit", "verify", "--db", db,
                                "--audit-key-file", key, "--checkpoint", cpf], capture_output=True, text=True, cwd=ROOT)
            self.assertEqual(r.returncode, 1, r.stderr)
            self.assertEqual(json.loads(r.stdout)["checkpoint"], "mismatch")
            self.assertNotIn(audit.load_keys(key)["keys"]["k1"], r.stdout + out.getvalue() + Path(cpf).read_text())


class HttpTests(unittest.TestCase):
    def test_role_checks_and_responses(self):
        t = TempGateway()
        t.options["audit_keys"] = K1
        with t:
            self.assertEqual(t.call("/v1/actions", {"tool": "read_file", "args": {"path": "a"}}, token="tok-bot1")[0],
                             201)
            code, cp = t.call("/v1/audit/checkpoint", token="tok-root")
            self.assertEqual(code, 200)
            self.assertEqual(set(cp), {"version", "seq", "head", "ts", "key_id", "mac"})
            for path, body, codes in (("/v1/audit/checkpoint", None, (401, 401, 403, 403, 200)),
                                      ("/v1/audit/verify", {"checkpoint": cp}, (401, 401, 403, 200, 200))):
                for token, code in zip((None, "wrong", "tok-bot1", "tok-rev", "tok-root"), codes):
                    with self.subTest(path=path, token=token):
                        self.assertEqual(t.call(path, body, token=token)[0], code)
            code, v = t.call("/v1/audit/verify", {"checkpoint": cp}, token="tok-rev")
            self.assertTrue(v["ok"])
            self.assertEqual(v["checkpoint"], "ok")
            self.assertNotIn(K1["keys"]["k1"], json.dumps(v) + json.dumps(cp))
            self.assertNotIn("args_digest", json.dumps(v))
            self.assertEqual(t.call("/v1/audit/verify", {"checkpoint": {**cp, "mac": "0"}}, token="tok-rev")[1]
                             ["checkpoint"], "invalid")
            self.assertEqual(t.call("/v1/audit/verify", token="tok-rev")[1]["checkpoint"], "not_supplied")

    def test_checkpoint_without_key_is_refused(self):
        with TempGateway() as t:
            self.assertEqual(t.call("/v1/audit/checkpoint", token="tok-root"),
                             (400, {"error": "audit key not configured"}))


if __name__ == "__main__":
    unittest.main()

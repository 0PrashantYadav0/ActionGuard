"""Workspace-read adapter (#10): reads stay under the root through traversal, symlinks and path replacement."""
import contextlib
import io
import json
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

from actionguard import Blocked, Guard
from actionguard.executor import MAX_READ, ExecutionFailed, digest, read_workspace, workspace_tool
from actionguard.redact import redact
from actionguard.server import MAX_STORED_RESULT, main
from test_hardening import TempGateway

INSIDE, SECRET = "inside the workspace\n", "OUTSIDE SECRET\n"


class WorkspaceReadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.root, self.outside = base / "root", base / "outside"
        (self.root / "notes").mkdir(parents=True)
        (self.root / "notes" / "hello.txt").write_text(INSIDE)
        self.outside.mkdir()
        (self.outside / "secret.txt").write_text(SECRET)
        (self.outside / "hello.txt").write_text(SECRET)

    def read(self, path):
        return read_workspace(str(self.root), path)

    def refused(self, path, reason=""):
        with self.assertRaises(ExecutionFailed) as cm:
            self.read(path)
        self.assertIn(reason, str(cm.exception))
        self.assertNotIn(SECRET.strip(), str(cm.exception))

    def test_normal_read(self):
        self.assertEqual(self.read("notes/hello.txt"),
                         {"path": "notes/hello.txt", "content": INSIDE, "size": len(INSIDE), "truncated": False})
        self.assertEqual(self.read("./notes//hello.txt")["content"], INSIDE)

    def test_bad_paths_are_refused(self):
        self.refused("", "empty path")
        self.refused("notes/\0hello.txt", "NUL")
        self.refused(".", "workspace root")

    def test_absolute_path(self):
        self.refused(str(self.outside / "secret.txt"), "absolute")
        self.refused("/etc/passwd", "absolute")

    def test_dotdot_traversal(self):
        for path in ("../outside/secret.txt", "notes/../../outside/secret.txt", "notes/../hello.txt", ".."):
            self.refused(path, "'..'")

    def test_symlinked_file_escape(self):
        (self.root / "escape").symlink_to(self.outside / "secret.txt")
        (self.root / "notes" / "rel").symlink_to("../../outside/secret.txt")
        (self.root / "inner").symlink_to("notes/hello.txt")  # even a link that stays inside is refused
        for path in ("escape", "notes/rel", "inner"):
            self.refused(path)

    def test_symlinked_directory_component(self):
        (self.root / "out").symlink_to(self.outside, target_is_directory=True)
        self.refused("out/secret.txt")
        self.refused("out/hello.txt")

    def test_path_replacement_after_the_file_exists(self):
        self.assertEqual(self.read("notes/hello.txt")["content"], INSIDE)
        (self.root / "notes").rename(self.root / "moved")
        (self.root / "notes").symlink_to(self.outside, target_is_directory=True)
        self.refused("notes/hello.txt")

    def test_racing_replacement_never_reads_outside(self):
        """Flip notes/ between the real directory and a symlink to outside/ while reading: no read may land
        outside, whichever instant the swap happens."""
        (self.root / "real").mkdir()
        (self.root / "notes" / "hello.txt").rename(self.root / "real" / "hello.txt")
        (self.root / "notes").rmdir()
        link = self.root / "link"
        link.symlink_to(self.outside, target_is_directory=True)
        stop = threading.Event()

        def flip():
            notes = self.root / "notes"
            while not stop.is_set():
                os.rename(self.root / "real", notes)
                os.rename(notes, self.root / "real")
                os.rename(link, notes)
                os.rename(notes, link)

        t = threading.Thread(target=flip)
        t.start()
        try:
            seen = set()
            for _ in range(2000):
                try:
                    seen.add(self.read("notes/hello.txt")["content"])
                except ExecutionFailed:
                    seen.add("refused")
        finally:
            stop.set()
            t.join()
        self.assertEqual(seen, {INSIDE, "refused"})  # never SECRET, and the race really ran

    def test_non_regular_files_are_refused(self):
        self.refused("notes", "not a regular file")
        if hasattr(os, "mkfifo"):
            os.mkfifo(self.root / "pipe")
            self.refused("pipe", "not a regular file")  # O_NONBLOCK: refused at once, no writer needed

    def test_hard_link_is_refused(self):
        os.link(self.outside / "secret.txt", self.root / "hard")
        self.refused("hard", "hard link")

    def test_missing_file_and_missing_root(self):
        self.refused("notes/nope.txt", "cannot open")
        shutil.rmtree(self.root)
        self.refused("notes/hello.txt", "workspace root unavailable")

    def test_size_cap_truncates(self):
        (self.root / "big.txt").write_bytes(b"a" * (MAX_READ + 10))
        r = self.read("big.txt")
        self.assertEqual((len(r["content"]), r["size"], r["truncated"]), (MAX_READ, MAX_READ + 10, True))
        (self.root / "exact.txt").write_bytes(b"b" * MAX_READ)
        self.assertFalse(self.read("exact.txt")["truncated"])

    def test_invalid_utf8_is_replaced(self):
        (self.root / "bin").write_bytes(b"ok\xff")
        self.assertEqual(self.read("bin")["content"], "ok�")

    def test_lookup_reports_never_happened(self):
        self.assertIsNone(workspace_tool(str(self.root)).lookup("any-key"))

    def test_main_refuses_a_missing_workspace(self):
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(io.StringIO()):
            main(["--demo", "--workspace", str(self.root / "missing"), "--db", str(self.root / "x.db")])
        self.assertIn("not a directory", str(cm.exception.code))


class WorkspaceGatewayTests(unittest.TestCase):
    def test_end_to_end_through_execute_api(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "notes").mkdir()
        (root / "notes" / "hello.txt").write_text(INSIDE)
        (root / "escape").symlink_to("/etc/passwd")
        rules = [{"id": "allow-ws", "tool": "read_workspace", "effect": "allow"}]
        t = TempGateway(rules=rules, default_decision="deny")
        t.options = {"registry": {"read_workspace": workspace_tool(str(root))}}
        with t:
            g = Guard("bot1", url=t.url, token="tok-bot1", poll_seconds=0.05)
            self.assertEqual(g.execute("read_workspace", path="notes/hello.txt"),
                             {"path": "notes/hello.txt", "content": INSIDE, "size": len(INSIDE), "truncated": False})
            for path in ("../etc/passwd", "/etc/passwd", "escape", "notes/../../x"):
                with self.subTest(path=path), self.assertRaises(Blocked) as cm:
                    g.execute("read_workspace", path=path)
                self.assertEqual(cm.exception.action["status"], "execution-failed")
            code, err = t.call("/v1/actions", {"tool": "read_workspace", "args": {"path": 7}}, token="tok-bot1")
            self.assertEqual((code, err["error"]), (400, "path must be a string"))
            rows = t.gw.store.db.execute("SELECT state FROM executions ORDER BY action_id").fetchall()
            self.assertEqual([r["state"] for r in rows], ["succeeded"] + ["failed"] * 4)


    def test_large_result_is_returned_but_not_stored(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "big.txt").write_bytes(b"password=hunter2 " + b"x" * (MAX_STORED_RESULT + 1))
        (root / "small.txt").write_bytes(b"y" * 100)
        t = TempGateway(rules=[{"id": "allow-ws", "tool": "read_workspace", "effect": "allow"}])
        t.options = {"registry": {"read_workspace": workspace_tool(str(root))}}
        with t:
            g = Guard("bot1", url=t.url, token="tok-bot1", poll_seconds=0.05)
            raw = read_workspace(str(root), "big.txt")
            redacted = redact(raw)
            self.assertNotEqual(raw, redacted)
            self.assertEqual(g.execute("read_workspace", path="big.txt"), redacted)
            self.assertEqual(g.execute("read_workspace", path="small.txt")["content"], "y" * 100)
            big, small = [json.loads(r["result"]) for r in
                          t.gw.store.db.execute("SELECT result FROM executions ORDER BY action_id")]
            self.assertEqual(small["content"], "y" * 100)
            self.assertEqual(set(big), {"result_omitted", "result_bytes", "result_digest"})
            self.assertEqual(big["result_digest"], digest(redacted))  # never the pre-redaction digest
            self.assertNotEqual(big["result_digest"], digest(raw))
            audited = t.gw.store.db.execute("SELECT data FROM audit WHERE event='execution_succeeded' "
                                            "ORDER BY seq LIMIT 1").fetchone()["data"]
            self.assertEqual(json.loads(audited)["result_digest"], digest(raw))  # the ledger keeps the original
            self.assertGreater(big["result_bytes"], MAX_STORED_RESULT)
            code, ex = t.call(f"/v1/actions/{t.gw.store.list(limit=2)[1]['id']}/execution", token="tok-bot1")
            self.assertEqual((code, ex["result"]), (200, big))
            self.assertTrue(t.gw.store.verify_chain()["ok"])

if __name__ == "__main__":
    unittest.main()

"""Ordered, resumable event stream and bounded subscribers (#12). Run: python -m unittest discover -s tests"""
import http.client
import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler
from unittest import mock

from actionguard import server
from test_hardening import TempGateway

REVIEWER = {"Authorization": "Bearer tok-rev"}
RATE = {"rate_limit": {"max_actions": 100000, "window_seconds": 1}}


class EventTests(unittest.TestCase):
    def setUp(self):
        self.t = TempGateway(**RATE).start()
        self.conns = []

    def tearDown(self):
        for c in self.conns:
            c.close()
        self.t.stop()
        self.t.tmp.cleanup()

    def get(self, path, headers=REVIEWER):
        """Open a request and return the response; streams stay open until tearDown."""
        conn = http.client.HTTPConnection("127.0.0.1", self.t.httpd.server_address[1], timeout=5)
        self.conns.append(conn)
        conn.request("GET", path, headers=headers)
        return conn.getresponse()

    def stream(self, path="/v1/events", headers=REVIEWER):
        resp = self.get(path, headers)
        self.assertEqual(resp.status, 200)
        return resp

    @staticmethod
    def read(resp, n):
        """The next n events as (id, message); stops early at end of stream. Socket timeout bounds the wait."""
        out, eid = [], None
        while len(out) < n:
            line = resp.fp.readline().decode()
            if not line:
                break
            if line.startswith("id: "):
                eid = int(line[4:])
            elif line.startswith("data: "):
                out.append((eid, json.loads(line[6:])))
        return out

    def submit(self, n=1, tool="run_shell", args=None):
        return [self.t.gw.submit("bot1", tool, args or {"command": "pwd"}) for _ in range(n)]

    def wait_subscribers(self, n):
        deadline = time.time() + 5
        while len(self.t.gw.subscribers) != n:
            self.assertLess(time.time(), deadline, "subscribers never registered")
            time.sleep(0.01)

    def test_failed_header_write_releases_the_slot(self):
        with mock.patch.object(BaseHTTPRequestHandler, "end_headers", side_effect=OSError("client gone")), \
                self.assertRaises((http.client.HTTPException, OSError)):
            self.get("/v1/events")
        self.wait_subscribers(0)

    def test_event_ids_strictly_increase(self):
        resp = self.stream()
        self.wait_subscribers(1)
        actions = self.submit(5)
        events = self.read(resp, 5)
        ids = [e[0] for e in events]
        self.assertEqual(ids, sorted(set(ids)))
        self.assertEqual([e[1]["data"]["id"] for e in events], [a["id"] for a in actions])

    def test_reconnect_replays_exactly_the_missed_events(self):
        resp = self.stream()
        self.wait_subscribers(1)
        self.submit(2)
        seen = self.read(resp, 2)
        missed = self.submit(3)
        for how in ("?since=", "header"):
            with self.subTest(how=how):
                path, headers = "/v1/events", dict(REVIEWER)
                if how == "header":  # the header wins over a stale since
                    headers["Last-Event-ID"] = str(seen[-1][0])
                    path += "?since=1"
                else:
                    path += f"?since={seen[-1][0]}"
                replay = self.read(self.stream(path, headers), 3)
                self.assertEqual([e[1]["data"]["id"] for e in replay], [a["id"] for a in missed])
                self.assertEqual([e[0] for e in replay], list(range(seen[-1][0] + 1, seen[-1][0] + 4)))

    def test_actions_created_between_snapshot_and_subscribe_are_delivered(self):
        snap = self.get("/v1/actions")
        cursor = int(snap.getheader("X-Event-Cursor"))
        self.assertEqual(json.loads(snap.read()), [])
        stats = self.get("/v1/stats")
        self.assertEqual(int(stats.getheader("X-Event-Cursor")), cursor)
        late = self.submit(2)
        resp = self.stream(f"/v1/events?since={cursor}")
        self.wait_subscribers(1)
        live = self.submit(1)
        self.assertEqual([e[1]["data"]["id"] for e in self.read(resp, 3)], [a["id"] for a in late + live])

    def test_expired_and_future_cursors_get_resync_first(self):
        for n in range(server.EVENT_BUFFER + 5):  # the first events fall out of the buffer
            self.t.gw.publish("ping", {"n": n})
        latest = self.t.gw.event_id
        for since in (latest - server.EVENT_BUFFER - 1, latest + 1, 0):
            with self.subTest(since=since):
                self.assertEqual(self.read(self.stream(f"/v1/events?since={since}"), 1),
                                 [(latest, {"type": "resync"})])
        self.assertEqual(self.read(self.stream(f"/v1/events?since={latest - server.EVENT_BUFFER}"), 1)[0][0],
                         latest - server.EVENT_BUFFER + 1)  # the oldest buffered event is still replayable
        self.assertEqual(self.get("/v1/events?since=abc").status, 400)

    def test_replay_is_redacted_and_rechecks_the_principal(self):
        cursor = self.t.gw.event_id
        self.submit(1, "send_email", {"to": "x@evil.io", "password": "hunter2-secret"})
        event = self.read(self.stream(f"/v1/events?since={cursor}"), 1)[0][1]
        self.assertNotIn("hunter2-secret", json.dumps(event))
        self.assertNotIn("args_digest", event["data"])
        self.assertIn("execution", event["data"])
        real, first = self.t.gw.principals.lookup, iter([True])
        self.t.gw.principals.lookup = lambda tok: real(tok) if next(first, False) else None
        resp = self.stream(f"/v1/events?since={cursor}")  # admitted, then revoked before the replay is sent
        self.assertEqual(resp.read(), b"")

    def test_slow_subscriber_is_dropped_without_blocking_publish(self):
        server.SUBSCRIBER_QUEUE, old = 5, server.SUBSCRIBER_QUEUE
        self.addCleanup(setattr, server, "SUBSCRIBER_QUEUE", old)
        gate = threading.Event()
        gate.set()
        real = self.t.gw.principals.lookup
        self.t.gw.principals.lookup = lambda tok: (gate.wait(5), real(tok))[1]
        slow = self.stream()
        self.wait_subscribers(1)
        gate.clear()  # the stream thread now stalls before its next send
        self.t.gw.publish("ping", {"n": 0})
        time.sleep(0.2)  # let it take event 0 and block
        start = time.monotonic()
        for n in range(1, 50):
            self.t.gw.publish("ping", {"n": n})
        self.assertLess(time.monotonic() - start, 1.0)  # publish never waits for a stalled stream
        self.assertEqual(self.t.gw.subscribers, [])  # its queue overflowed and it was dropped
        gate.set()
        got = self.read(slow, 100)  # drains what it had queued, then the server closes the stream
        self.assertEqual([m["data"]["n"] for _, m in got], list(range(6)))
        resumed = self.read(self.stream(headers={**REVIEWER, "Last-Event-ID": str(got[-1][0])}), 44)
        self.assertEqual([m["data"]["n"] for _, m in resumed], list(range(6, 50)))  # nothing lost

    def test_live_subscriber_keeps_receiving_while_another_is_stuck(self):
        stuck = server.queue.Queue(maxsize=server.SUBSCRIBER_QUEUE)  # a subscriber whose thread never reads
        for _ in range(server.SUBSCRIBER_QUEUE - 1):
            stuck.put_nowait((0, "{}"))
        self.t.gw.subscribers.append(stuck)
        resp = self.stream()
        self.wait_subscribers(2)
        start = time.monotonic()
        for n in range(10):
            self.t.gw.publish("ping", {"n": n})
        self.assertLess(time.monotonic() - start, 1.0)
        self.assertNotIn(stuck, self.t.gw.subscribers)
        self.assertEqual(stuck.qsize(), server.SUBSCRIBER_QUEUE)  # bounded: it never grew past the limit
        self.assertEqual([m["data"]["n"] for _, m in self.read(resp, 10)], list(range(10)))

    def test_subscriber_limit(self):
        for _ in range(server.MAX_SUBSCRIBERS):
            self.stream()
        self.wait_subscribers(server.MAX_SUBSCRIBERS)
        resp = self.get("/v1/events")
        self.assertEqual(resp.status, 503)
        self.assertIn("too many", json.loads(resp.read())["error"])

    def test_old_pending_found_by_paging(self):
        old = self.submit(1, "send_email", {"to": "x@evil.io", "body": "old"})[0]
        self.assertEqual(old["status"], "pending")
        self.submit(300, "send_email", {"to": "y@evil.io", "body": "newer"})
        recent = json.loads(self.get("/v1/actions").read())
        self.assertNotIn(old["id"], [a["id"] for a in recent])  # the default feed no longer shows it
        found, before = [], ""
        while True:
            page = json.loads(self.get(f"/v1/actions?status=pending&limit=200{before}").read())
            found += page
            if len(page) < 200:
                break
            before = f"&before={page[-1]['id']}"
        self.assertEqual(len(found), 301)
        self.assertEqual(found[-1]["id"], old["id"])

    def test_agents_and_anonymous_cannot_stream(self):
        for headers, code in (({}, 401), ({"Authorization": "Bearer tok-bot1"}, 403),
                              ({"Authorization": "Bearer tok-bot1", "Last-Event-ID": "1"}, 403)):
            with self.subTest(headers=headers):
                self.assertEqual(self.get("/v1/events?since=1", headers).status, code)
        self.assertEqual(self.t.gw.subscribers, [])
        agent_list = self.get("/v1/actions", {"Authorization": "Bearer tok-bot1"})
        self.assertEqual(agent_list.status, 200)
        self.assertIsNone(agent_list.getheader("X-Event-Cursor"))  # agents never learn the global event counter


if __name__ == "__main__":
    unittest.main()

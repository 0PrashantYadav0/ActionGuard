"""ActionGuard gateway: HTTP API + live event stream + dashboard. Stdlib only."""
import argparse
import collections
import hashlib
import json
import os
import queue
import re
import secrets
import sys
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .audit import gen_key, load_keys
from .engine import Engine, Policy, PolicyError
from .executor import ExecutionFailed, canonical, digest, payment_tool, validate, workspace_tool
from .redact import redact
from .store import STATUSES, Refused, Store

HERE = Path(__file__).resolve().parent
DASHBOARD = HERE / "dashboard.html"
DEFAULT_POLICY = HERE / "policies" / "default.json"
DEMO_POLICY = HERE / "policies" / "demo.json"
MAX_BODY = 1_000_000
NAME_RX = re.compile(r"^[\w.\-:]{1,64}\Z")
MAX_DEPTH = 32  # nesting limit for action arguments
MAX_ID = 2 ** 63 - 1  # SQLite INTEGER range
KEY_RX = re.compile(r"^[A-Za-z0-9_.:-]{1,128}\Z")  # idempotency keys
PAYLOAD_RETENTION = 86400  # seconds an unexecuted payload snapshot is kept
MAX_STORED_RESULT = 65_536  # bytes of canonical JSON kept per execution result; larger ones keep a summary


def _too_deep(value, limit=MAX_DEPTH):
    stack = [(value, 0)]
    while stack:
        v, d = stack.pop()
        if d > limit:
            return True
        if isinstance(v, dict):
            stack.extend((x, d + 1) for x in v.values())
        elif isinstance(v, list):
            stack.extend((x, d + 1) for x in v)
    return False


def _no_constants(c):
    raise ValueError(f"non-finite number {c} is not allowed")
ROLES = {"agent": 0, "reviewer": 1, "admin": 2}
SESSION_TTL = 8 * 3600
SUBSCRIBER_QUEUE = 1000  # events a stream may fall behind before it is dropped
MAX_SUBSCRIBERS = 50  # ponytail: one thread per open stream; an async server if hundreds of dashboards watch
EVENT_BUFFER = 2000  # recent events kept for reconnect replay
DEMO_AGENTS = ("devops-bot", "research-bot", "finance-bot", "loop-bot", "claude-agent", "eval-bot")


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


class Principals:
    """Who may call the gateway. Tokens are stored only as SHA-256 hashes.

    File format: {"principals": [{"name": "devops-bot", "role": "agent", "token_sha256": "<hex>"}]}
    Revoke a credential by deleting its entry and calling POST /v1/principals/reload.
    """

    def __init__(self, entries):
        self.by_hash = {}
        for e in entries:
            name, role, h = e.get("name"), e.get("role"), e.get("token_sha256", "")
            if not (isinstance(name, str) and NAME_RX.match(name)):
                raise ValueError(f"principal name must match {NAME_RX.pattern}: {name!r}")
            if role not in ROLES:
                raise ValueError(f"principal {name}: role must be one of {list(ROLES)}")
            if not re.fullmatch(r"[0-9a-f]{64}", str(h)):
                raise ValueError(f"principal {name}: token_sha256 must be 64 hex characters")
            self.by_hash[h] = (name, role)

    @classmethod
    def load(cls, path):
        with open(path) as f:
            return cls(json.load(f)["principals"])

    @classmethod
    def demo(cls):
        """Public, well-known credentials. Only ever used when --demo is passed explicitly."""
        entries = [{"name": "admin", "role": "admin", "token_sha256": token_hash("demo-admin-token")},
                   {"name": "reviewer", "role": "reviewer", "token_sha256": token_hash("demo-reviewer-token")}]
        entries += [{"name": a, "role": "agent", "token_sha256": token_hash(f"demo-agent-{a}")} for a in DEMO_AGENTS]
        return cls(entries)

    def lookup(self, token):
        return self.by_hash.get(token_hash(token)) if token else None


class Gateway:
    """Everything the HTTP layer needs, kept separate so tests can drive it directly."""

    def __init__(self, policy_path, db_path, principals, principals_path=None, expiry_interval=1.0,
                 registry=None, exec_window=300.0, audit_keys=None):
        self.policy_path = policy_path
        self.registry = registry or {}  # tool name -> executor.Tool the gateway runs itself
        self.exec_window = exec_window  # seconds an authorization stays executable
        self.principals_path = principals_path
        self.engine = Engine(Policy.load(policy_path))
        self.store = Store(db_path, audit_keys)
        self.store.backfill_deadlines(self.engine.policy.approval_timeout)
        self.engine.lockdown = self.store.lockdown()  # a kill switch survives restarts
        self.principals = principals
        self.sessions = {}  # session id -> (name, role, expires_at)
        self.session_lock = threading.Lock()  # principals swap and session creation never interleave
        self.subscribers = []
        self.sub_lock = threading.Lock()
        self.events = collections.deque(maxlen=EVENT_BUFFER)  # (id, json) for replay
        # Ids start at the clock in microseconds so a cursor from before a restart is never mistaken for one of
        # this run's events: it is older than the buffer and gets a resync.
        self.event_id = time.time_ns() // 1000
        self.lock = threading.Lock()  # submit, execution admission, lockdown and policy swaps never interleave
        self._recover_executions()
        self._stop = threading.Event()
        self._expirer = threading.Thread(target=self._expire_loop, args=(expiry_interval,), daemon=True)
        self._expirer.start()

    def close(self):
        self._stop.set()
        self._expirer.join(5)
        self.store.close()

    def publish(self, kind, data):
        msg = json.dumps({"type": kind, "data": data})
        with self.sub_lock:  # one order for ids, buffer and every queue
            self.event_id += 1
            event = (self.event_id, msg)
            self.events.append(event)
            for q in list(self.subscribers):
                try:
                    q.put_nowait(event)
                except queue.Full:  # a slow dashboard is dropped, never allowed to block agents
                    self.subscribers.remove(q)

    def submit(self, agent, tool, args):
        spec = self.registry.get(tool)
        if spec and (err := validate(spec, args)):
            raise Refused(400, err)
        with self.lock:
            p = self.engine.policy
            verdict = self.engine.evaluate(agent, tool, args, policy=p)  # decided on the original arguments
            action = self.store.record(agent, tool, redact(args, p.redact_fields), verdict, p.approval_timeout,
                                       digest(args), canonical(args) if spec else None)
        self.publish("action", action)
        return action

    # --- gateway-owned execution ---------------------------------------------
    def execute(self, action_id, agent, key, client_digest=None):
        """Run an authorized action with the gateway's own credentials. Never retries a dispatch."""
        action = self.store.get(action_id)
        if not action or action["agent"] != agent:
            raise Refused(404, "not found")
        spec = self.registry.get(action["tool"])
        if not spec:
            raise Refused(400, "tool is not executed by the gateway")
        with self.lock:  # lockdown and policy reloads cannot slip between the checks and the claim
            execution, args = self.store.claim_execution(action_id, agent, key, client_digest,
                                                         self.engine.policy.digest, self.exec_window)
        if args is None:  # this key already claimed the action: report, never dispatch again
            return execution
        self.publish("action", self.store.get(action_id))
        error = None
        try:
            result = spec.run(args, key)
            canonical(result)  # a result that cannot be digested and stored cannot be vouched for
            to = "succeeded"
        except ExecutionFailed as e:
            to, result, error = "failed", None, e
        except Exception as e:  # timeout, 5xx, adapter bug: it may have happened downstream
            to, result, error = "uncertain", None, e
        try:
            return self._finish(action_id, "running", to, result=result, error=error)
        except Exception as e:  # e.g. database busy: name the stuck row, never the result or arguments
            print(f"execution of action {action_id}: outcome {to!r} not recorded ({type(e).__name__}); it stays "
                  "'running' until a restart reconciles it", file=sys.stderr)
            raise

    def _finish(self, action_id, frm, to, event=None, data=None, result=None, error=None):
        fields = self.engine.policy.redact_fields
        data = dict(data or {})
        if error is not None:
            error = redact(str(error)[:500] or type(error).__name__, fields)
            data["error"] = error
        stored = None
        if result is not None:
            data["result_digest"] = digest(result)
            result = stored = redact(result, fields)
            size = len(canonical(result).encode())
            if size > MAX_STORED_RESULT:  # a 1 MiB read per call would fill the disk: keep a summary only
                # digest of the redacted copy: the API serves this, and a pre-redaction digest would let a
                # reader confirm guesses of redacted values offline (the audit ledger keeps that one)
                stored = {"result_omitted": True, "result_bytes": size, "result_digest": digest(result)}
        execution = self.store.finish_execution(action_id, frm, to, event or f"execution_{to}", data, stored, error)
        if execution:
            if stored is not result:
                execution["result"] = result  # this response is the only copy of the full result
            self.publish("action", self.store.get(action_id))
        return execution

    def reconcile(self, action_id, state, note, by):
        """Resolve an uncertain execution by hand. None if it is not uncertain."""
        return self._finish(action_id, "uncertain", state, "execution_reconciled",
                            {"by": by, "state": state, "note": redact(note, self.engine.policy.redact_fields)})

    def _recover_executions(self):
        """After a crash nobody knows whether a running dispatch happened: mark it uncertain, then ask
        the downstream service by idempotency key. Never re-dispatch."""
        for aid, _, _ in self.store.executions_in("running"):
            self._finish(aid, "running", "uncertain", data={"reason": "gateway restarted during execution"})
        # ponytail: lookups run one by one at startup; move them to the worker if many pile up
        for aid, tool, key in self.store.executions_in("uncertain"):
            if tool not in self.registry:
                continue
            try:
                record = self.registry[tool].lookup(key)
                if record is not None:
                    canonical(record)
            except Exception:  # service still unsure, down or answering nonsense: stays uncertain
                continue
            try:
                if record is None:
                    self._finish(aid, "uncertain", "failed", "execution_reconciled",
                                 {"by": "lookup", "state": "failed"}, error="not found downstream: never dispatched")
                else:
                    self._finish(aid, "uncertain", "succeeded", "execution_reconciled",
                                 {"by": "lookup", "state": "succeeded"}, result=record)
            except Exception as e:  # one bad execution never keeps the gateway from starting
                print(f"reconciling execution {aid}: {e}", file=sys.stderr)

    def resolve(self, action_id, approve, by):
        action = self.store.resolve(action_id, approve, by)
        if action:
            self.publish("action", action)
        return action

    def expire(self):
        for action in self.store.expire_stale():
            self.publish("action", action)

    def _expire_loop(self, interval):
        while not self._stop.wait(interval):
            try:
                self.expire()
                self.store.purge_payloads(time.time() - PAYLOAD_RETENTION)
            except Exception as e:  # keep the worker alive; the next tick retries
                print(f"expiry worker: {e}", file=sys.stderr)

    def set_lockdown(self, on, by):
        with self.lock:
            revoked = self.store.set_lockdown(on, by)
            self.engine.lockdown = on
        self.publish("lockdown", {"enabled": on})
        for action in revoked:
            self.publish("action", action)

    def reload_policy(self, by):
        """Validate fully, audit, then activate. Any failure leaves the active policy in place."""
        candidate = Policy.load(self.policy_path)
        with self.lock:  # never swap mid-submission: one submission sees one policy
            self._log_policy(candidate, by)
            self.engine.policy = candidate
        self.publish("policy", {"name": candidate.name, "digest": candidate.digest})

    def _log_policy(self, candidate, by):
        self.store.log_event("policy_reloaded", {"by": by, "policy": candidate.name, "digest": candidate.digest,
                                                 "previous_digest": self.engine.policy.digest})

    def reload_principals(self, by):
        """Validate, audit, then activate. Any failure leaves the old set (and its sessions) in place."""
        candidate = Principals.load(self.principals_path)
        with self.session_lock:
            self.store.log_event("principals_reloaded", {"by": by, "count": len(candidate.by_hash)})
            self.principals = candidate
            self.sessions.clear()  # revocation takes effect for browser sessions too

    # --- browser sessions ----------------------------------------------------
    def login(self, token):
        """Exchange a reviewer/admin token for a session id. Returns (name, role, sid) or None."""
        with self.session_lock:  # lookup and creation see the same principal set
            p = self.principals.lookup(token)
            if not p or ROLES[p[1]] < ROLES["reviewer"]:
                return None
            sid = secrets.token_urlsafe(32)
            self.sessions[sid] = (p[0], p[1], time.time() + SESSION_TTL)
            return (*p, sid)

    def session(self, sid):
        s = self.sessions.get(sid)
        if s and s[2] > time.time():
            return s[0], s[1]
        self.sessions.pop(sid, None)
        return None


def make_handler(gw):
    class Handler(BaseHTTPRequestHandler):
        server_version = "ActionGuard/1.1"

        def log_message(self, *a):  # keep the console for the presenter
            pass

        # --- helpers --------------------------------------------------------
        def _send(self, code, body, ctype="application/json", headers=()):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in headers:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _json_body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n < 0 or n > MAX_BODY:
                raise ValueError("invalid body length")
            try:
                body = json.loads(self.rfile.read(n) or b"{}", parse_constant=_no_constants)
            except RecursionError:
                raise ValueError("body is nested too deeply") from None
            if not isinstance(body, dict):
                raise ValueError("body must be a JSON object")
            if _too_deep(body):
                raise ValueError(f"body is nested more than {MAX_DEPTH} levels deep")
            return body

        def _principal(self):
            """(name, role, via) from a bearer token or a browser session cookie, else None."""
            auth = self.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                p = gw.principals.lookup(auth[7:].strip())
                return (*p, "bearer") if p else None
            cookie = SimpleCookie(self.headers.get("Cookie", ""))
            if "ag_session" in cookie and (p := gw.session(cookie["ag_session"].value)):
                return (*p, "cookie")
            return None

        def _csrf_ok(self):
            """Cookie-authenticated writes must come from our own page (custom header + same origin)."""
            if self.headers.get("X-ActionGuard-CSRF") != "1":
                return False
            origin = self.headers.get("Origin")
            return origin is None or urlparse(origin).netloc == self.headers.get("Host")

        def _require(self, who, role):
            if not who:
                self._send(401, {"error": "authentication required"})
                return False
            if ROLES[who[1]] < ROLES[role]:
                self._send(403, {"error": f"{role} role required"})
                return False
            return True

        # --- routes ---------------------------------------------------------
        def do_GET(self):
            url = urlparse(self.path)
            path, qs = url.path, parse_qs(url.query)
            if path == "/":
                return self._send(200, DASHBOARD.read_bytes(), "text/html; charset=utf-8",
                                  [("Content-Security-Policy", "default-src 'self'; style-src 'unsafe-inline'; "
                                    "script-src 'unsafe-inline'"), ("X-Frame-Options", "DENY")])
            if path == "/v1/health":
                return self._send(200, {"ok": True, "lockdown": gw.engine.lockdown})
            who = self._principal()
            if path == "/v1/me":
                return self._send(200, {"name": who[0], "role": who[1]}) if who else \
                    self._send(401, {"error": "not logged in"})
            if m := re.fullmatch(r"/v1/actions/(\d+)(/execution)?", path):
                if not self._require(who, "agent"):
                    return
                action = gw.store.get(int(m[1])) if int(m[1]) <= MAX_ID else None
                if not action or (who[1] == "agent" and action["agent"] != who[0]):
                    return self._send(404, {"error": "not found"})  # agents can't probe others' IDs
                if not m[2]:
                    return self._send(200, action)
                execution = gw.store.execution(action["id"])
                if not execution:
                    return self._send(404, {"error": "no execution"})
                if who[1] != "agent":  # only the owning agent sees the digest of the unredacted arguments
                    del execution["args_digest"]
                return self._send(200, execution)
            if path == "/v1/actions":
                if not self._require(who, "agent"):
                    return
                status = qs.get("status", [None])[0]
                if status is not None and status not in STATUSES:
                    return self._send(400, {"error": f"status must be one of {list(STATUSES)}"})
                try:
                    limit = int(qs.get("limit", ["200"])[0])
                    before = int(qs["before"][0]) if "before" in qs else None
                    if not 1 <= limit <= 1000 or (before is not None and not 0 <= before <= MAX_ID):
                        raise ValueError
                except ValueError:
                    return self._send(400, {"error": "limit must be 1-1000 and before a valid id"})
                agent = who[0] if who[1] == "agent" else qs.get("agent", [None])[0]
                # read before the query: whatever happens during it is replayed after it. Agents cannot stream, and
                # the gateway-wide counter would tell them how busy everyone else is.
                cursor = [] if who[1] == "agent" else [("X-Event-Cursor", str(gw.event_id))]
                return self._send(200, gw.store.list(limit=limit, status=status, agent=agent, before=before),
                                  headers=cursor)
            if not self._require(who, "reviewer"):
                return
            if path == "/v1/stats":
                cursor = gw.event_id
                return self._send(200, {**gw.store.stats(), "lockdown": gw.engine.lockdown},
                                  headers=[("X-Event-Cursor", str(cursor))])
            if path == "/v1/policy":
                return self._send(200, {**gw.engine.policy.raw, "digest": gw.engine.policy.digest})
            if path == "/v1/audit/verify":
                return self._send(200, gw.store.verify_chain())
            if path == "/v1/audit/checkpoint":
                if not self._require(who, "admin"):
                    return
                try:
                    return self._send(200, gw.store.checkpoint())
                except Refused as e:
                    return self._send(e.code, {"error": str(e)})
            if path == "/v1/events":
                return self._stream(self.headers.get("Last-Event-ID") or qs.get("since", [None])[0])
            self._send(404, {"error": "not found"})

        def do_POST(self):
            path = urlparse(self.path).path
            try:
                body = self._json_body()
            except (ValueError, json.JSONDecodeError) as e:
                return self._send(400, {"error": str(e)})

            if path == "/v1/session":  # browser login: exchange a reviewer/admin token for a cookie
                p = gw.login(str(body.get("token", "")))
                if not p:
                    return self._send(401, {"error": "invalid reviewer or admin token"})
                name, role, sid = p
                return self._send(200, {"name": name, "role": role}, headers=[(
                    "Set-Cookie", f"ag_session={sid}; HttpOnly; SameSite=Strict; Path=/; Max-Age={SESSION_TTL}")])

            who = self._principal()
            if who and who[2] == "cookie" and not self._csrf_ok():
                return self._send(403, {"error": "cross-site request rejected"})
            if path == "/v1/session/logout":
                cookie = SimpleCookie(self.headers.get("Cookie", ""))
                if "ag_session" in cookie:
                    gw.sessions.pop(cookie["ag_session"].value, None)
                return self._send(200, {"ok": True}, headers=[("Set-Cookie", "ag_session=; Path=/; Max-Age=0")])

            if path == "/v1/actions":
                if not self._require(who, "agent"):
                    return
                if who[1] != "agent":
                    return self._send(403, {"error": "only agent credentials submit actions"})
                agent, tool, args = body.get("agent", who[0]), body.get("tool"), body.get("args", {})
                if agent != who[0]:  # identity comes from the credential, never from the request body
                    return self._send(403, {"error": f"credential belongs to {who[0]!r}, not {agent!r}"})
                if not (isinstance(tool, str) and NAME_RX.match(tool)):
                    return self._send(400, {"error": "tool must match " + NAME_RX.pattern})
                if not isinstance(args, dict):
                    return self._send(400, {"error": "args must be an object"})
                try:
                    return self._send(201, gw.submit(who[0], tool, args))
                except Refused as e:
                    return self._send(e.code, {"error": str(e)})

            if m := re.fullmatch(r"/v1/actions/(\d+)/execute", path):
                if not self._require(who, "agent"):
                    return
                if who[1] != "agent":
                    return self._send(403, {"error": "only agent credentials execute actions"})
                key, client_digest = body.get("idempotency_key"), body.get("args_digest")
                if not (isinstance(key, str) and KEY_RX.match(key)):
                    return self._send(400, {"error": "idempotency_key must match " + KEY_RX.pattern})
                if client_digest is not None and not (isinstance(client_digest, str)
                                                      and re.fullmatch(r"[0-9a-f]{64}", client_digest)):
                    return self._send(400, {"error": "args_digest must be 64 lowercase hex characters"})
                try:
                    if int(m[1]) > MAX_ID:
                        raise Refused(404, "not found")
                    return self._send(200, gw.execute(int(m[1]), who[0], key, client_digest))
                except Refused as e:
                    return self._send(e.code, {"error": str(e)})

            if m := re.fullmatch(r"/v1/actions/(\d+)/(approve|reject)", path):
                if not self._require(who, "reviewer"):
                    return
                if int(m[1]) > MAX_ID:
                    return self._send(404, {"error": "not found"})
                action = gw.resolve(int(m[1]), m[2] == "approve", who[0])
                return self._send(200, action) if action else \
                    self._send(409, {"error": "not pending: already decided, expired, revoked, or lockdown is on"})

            if path == "/v1/audit/verify":  # against a checkpoint the caller kept outside this host
                if not self._require(who, "reviewer"):
                    return
                return self._send(200, gw.store.verify_chain(checkpoint=body.get("checkpoint")))

            # Everything below changes what agents may do: admin only.
            if not self._require(who, "admin"):
                return
            if path == "/v1/lockdown":
                enabled = body.get("enabled")
                if not isinstance(enabled, bool):
                    return self._send(400, {"error": "enabled must be true or false"})
                gw.set_lockdown(enabled, who[0])
                return self._send(200, {"lockdown": gw.engine.lockdown})
            if path == "/v1/policy/reload":
                try:
                    gw.reload_policy(who[0])
                except Exception as e:  # bad file or failed audit write: keep serving the old policy
                    return self._send(400, {"error": f"policy rejected, old policy kept: {e}",
                                            "active_digest": gw.engine.policy.digest})
                return self._send(200, {"policy": gw.engine.policy.name, "digest": gw.engine.policy.digest})
            if m := re.fullmatch(r"/v1/actions/(\d+)/reconcile", path):
                state, note = body.get("state"), body.get("note")
                if state not in ("succeeded", "failed") or not isinstance(note, str):
                    return self._send(400, {"error": "state must be succeeded or failed, note a string"})
                execution = gw.reconcile(int(m[1]), state, note, who[0]) if int(m[1]) <= MAX_ID else None
                if not execution:
                    return self._send(409, {"error": "no uncertain execution for this action"})
                del execution["args_digest"]  # owner agent only
                return self._send(200, execution)
            if path == "/v1/principals/reload":
                if not gw.principals_path:
                    return self._send(400, {"error": "gateway was not started with --principals"})
                try:
                    gw.reload_principals(who[0])
                except Exception as e:
                    return self._send(400, {"error": f"principals rejected, old set kept: {e}"})
                return self._send(200, {"principals": len(gw.principals.by_hash)})
            self._send(404, {"error": "not found"})

        def _stream(self, since):
            """Replay buffered events after `since`, then live ones, with no gap or duplicate between them."""
            try:
                since = int(since) if since is not None else None
            except ValueError:
                return self._send(400, {"error": "Last-Event-ID and since must be an event id"})
            q = queue.Queue(maxsize=SUBSCRIBER_QUEUE)
            with gw.sub_lock:  # the replay slice and the live queue start at the same event
                if len(gw.subscribers) >= MAX_SUBSCRIBERS:
                    q = None
                else:
                    gw.subscribers.append(q)
                    oldest = gw.events[0][0] if gw.events else gw.event_id + 1
                    if since is None:
                        backlog = []
                    elif since > gw.event_id or since < oldest - 1:  # from another run, or older than the buffer
                        backlog = [(gw.event_id, '{"type": "resync"}')]
                    else:
                        backlog = [e for e in gw.events if e[0] > since]
            if q is None:
                return self._send(503, {"error": f"too many live streams (limit {MAX_SUBSCRIBERS})"})
            backlog = collections.deque(backlog)
            try:  # from here on the slot is always released, even if the headers cannot be written
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                self.connection.settimeout(60)  # a client that stops reading cannot hold this thread forever
                while True:
                    if backlog:
                        event = backlog.popleft()
                    else:
                        try:
                            event = q.get(timeout=15)
                        except queue.Empty:
                            event = None
                    who = self._principal()  # logout, expiry or revocation ends an open stream before it sends more
                    if not who or ROLES[who[1]] < ROLES["reviewer"]:
                        return
                    self.wfile.write(f"id: {event[0]}\ndata: {event[1]}\n\n".encode() if event else b": keepalive\n\n")
                    self.wfile.flush()
                    with gw.sub_lock:
                        dropped = q not in gw.subscribers
                    if dropped and q.empty() and not backlog:  # too slow: close; the browser resumes from its last id
                        return
            except OSError:  # client went away, or stopped reading for a minute
                pass
            finally:
                with gw.sub_lock:
                    if q in gw.subscribers:
                        gw.subscribers.remove(q)

    return Handler


def serve(gw, host="127.0.0.1", port=8700):
    httpd = ThreadingHTTPServer((host, port), make_handler(gw))
    httpd.daemon_threads = True
    return httpd


def main(argv=None):
    ap = argparse.ArgumentParser(prog="actionguard", description="ActionGuard execution firewall gateway")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8700)
    ap.add_argument("--policy", help="policy file (default: built-in conservative policy; demo policy with --demo)")
    ap.add_argument("--principals", help="JSON file of agent/reviewer/admin credentials (token hashes)")
    ap.add_argument("--demo", action="store_true", help="use the demo policy and PUBLIC demo credentials")
    ap.add_argument("--db", default="actionguard.db")
    ap.add_argument("--audit-key-file", metavar="PATH",
                    help="HMAC keys for the audit ledger (default with --demo: <db>.auditkey, created if missing)")
    ap.add_argument("--gen-audit-key", metavar="PATH", help="create or rotate an audit key file, then exit")
    ap.add_argument("--hash-token", metavar="TOKEN", help="print the SHA-256 to put in a principals file, then exit")
    ap.add_argument("--payment-service", metavar="URL",
                    help="execute transfer_funds through this payments service (token: ACTIONGUARD_PAYMENT_TOKEN)")
    ap.add_argument("--workspace", metavar="DIR", help="execute read_workspace: read files under DIR only")
    a = ap.parse_args(argv)

    if a.hash_token:
        return print(token_hash(a.hash_token))
    if a.gen_audit_key:
        os.umask(0o077)
        return print(f"audit key {gen_key(a.gen_audit_key)} is now current in {a.gen_audit_key}")
    if a.principals:
        principals = Principals.load(a.principals)
    elif a.demo:
        principals = Principals.demo()
    else:
        sys.exit("No credentials configured. Pass --principals <file> (see docs), or --demo for a local demo "
                 "with public demo tokens.")
    registry = {}
    if a.payment_service:
        token = os.environ.get("ACTIONGUARD_PAYMENT_TOKEN")
        if not token:
            sys.exit("--payment-service needs the downstream token in ACTIONGUARD_PAYMENT_TOKEN.")
        if not token.isprintable() or token != token.strip():  # never echo it: it is a credential
            sys.exit("ACTIONGUARD_PAYMENT_TOKEN has surrounding whitespace or non-printable characters.")
        tool = payment_tool(a.payment_service, token)
        registry[tool.name] = tool
    if a.workspace:
        if not os.path.isdir(a.workspace):
            sys.exit(f"--workspace {a.workspace} is not a directory.")
        tool = workspace_tool(os.path.abspath(a.workspace))
        registry[tool.name] = tool
    policy = a.policy or str(DEMO_POLICY if a.demo else DEFAULT_POLICY)
    os.umask(0o077)  # db, payload store and SQLite journals are private to the gateway user
    key_file = a.audit_key_file or (f"{a.db}.auditkey" if a.demo else None)
    try:
        if key_file and not a.audit_key_file and not os.path.exists(key_file):
            Store(a.db).close()  # refuses a ledger with authenticated records: a new key would fail them all
            gen_key(key_file)
        audit_keys = load_keys(key_file) if key_file else None
    except (OSError, ValueError) as e:
        sys.exit(f"Audit key file: {e}")
    try:
        gw = Gateway(policy, a.db, principals, principals_path=a.principals, registry=registry, audit_keys=audit_keys)
    except PolicyError as e:
        sys.exit(f"Invalid policy {policy}: {e}")
    except ValueError as e:  # e.g. a keyed ledger started without its key
        sys.exit(str(e))
    httpd = serve(gw, a.host, a.port)
    sys.stdout.reconfigure(line_buffering=True)
    print(f"ActionGuard gateway  ->  http://{a.host}:{a.port}/")
    print(f"policy: {gw.engine.policy.name} ({len(gw.engine.policy.rules)} rules, "
          f"digest {gw.engine.policy.digest[:12]})   db: {a.db}   lockdown: {gw.engine.lockdown}")
    if audit_keys:
        print(f"audit: HMAC-authenticated records, key {audit_keys['current']} from {key_file}")
    else:
        print("WARNING: no --audit-key-file: new audit records are only hash-chained (legacy v1), so anyone "
              "who can write the database can rewrite them undetected.", file=sys.stderr)
    if a.payment_service:
        print(f"gateway-owned execution: transfer_funds -> {a.payment_service}")
    if a.workspace:
        print(f"gateway-owned execution: read_workspace -> files under {os.path.abspath(a.workspace)}")
    if a.demo and not a.principals:
        print("DEMO MODE: public credentials. Dashboard login: demo-admin-token. Never expose this port.")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        gw.close()

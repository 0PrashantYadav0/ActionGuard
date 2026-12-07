"""Client SDK — the enforcement point that lives inside the agent process.

    guard = Guard(agent="devops-bot", token=os.environ["ACTIONGUARD_TOKEN"])

    @guard.protect("run_shell")
    def run_shell(command): ...

Every call to run_shell now asks the gateway first. Denied -> Blocked is raised and the
function body never runs. Review -> the call waits for a human, up to max_wait seconds.
Gateway down or answering nonsense -> Blocked (fail closed).

For tools the gateway runs itself (it holds their credentials), call guard.execute(tool, **args):
the gateway checks, waits for approval if needed, runs the approved snapshot and returns the result.

This is cooperative enforcement: it protects the functions you wrap. An agent that holds the
raw capability (credentials, a shell) can still call it directly; see docs/04-threat-model.md.
"""
import contextlib
import functools
import http.client
import inspect
import json
import os
import threading
import time
import urllib.error
import urllib.request
import uuid

from .executor import digest

STATUSES = {"allowed", "denied", "pending", "approved", "rejected", "expired", "revoked"}
EXEC_STATES = {"running", "succeeded", "failed", "uncertain"}


class Blocked(Exception):
    def __init__(self, action):
        self.action = action
        reasons = action.get("reasons") if isinstance(action.get("reasons"), list) else []
        why = "; ".join(str(r.get("description", "")) for r in reasons
                        if isinstance(r, dict) and r.get("effect") != "allow")
        super().__init__(f"ActionGuard blocked {action.get('tool')} [{action.get('status')}]: {why}")


def _local_block(tool, status, why):
    return Blocked({"tool": tool, "status": status, "reasons": [{"effect": "deny", "description": why}]})


@contextlib.contextmanager
def _fail_closed(tool):
    """Turn every way of talking to the gateway going wrong into Blocked."""
    try:
        yield
    except urllib.error.HTTPError as e:
        try:
            detail = str(json.loads(e.read()).get("error", ""))[:200]
        except (ValueError, AttributeError):
            detail = ""
        raise _local_block(tool, "gateway-error", f"gateway rejected the request: HTTP {e.code} {detail}") from e
    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
        raise _local_block(tool, "gateway-unreachable", f"fail-closed: {e}") from e
    except ValueError as e:  # body was not JSON
        raise _local_block(tool, "invalid-response", "gateway returned an invalid response") from e


def _lost(e):
    """True when a request may have reached the gateway but its answer was lost (network or 5xx)."""
    if not isinstance(e, urllib.error.HTTPError):
        return True
    if e.code < 500:
        return False
    e.close()  # the 5xx body is dropped
    return True


def _freeze(args, tool):
    """A private JSON copy of the arguments: what is checked is exactly what runs."""
    try:
        return json.loads(json.dumps(args, allow_nan=False))
    except (TypeError, ValueError) as e:
        raise _local_block(tool, "invalid-args", f"arguments must be plain JSON values: {e}") from None


class Guard:
    def __init__(self, agent, url="http://127.0.0.1:8700", token=None, poll_seconds=1.0, max_wait=300.0,
                 on_pending=None):
        self.agent = agent
        self.url = url.rstrip("/")
        self.token = token or os.environ.get("ACTIONGUARD_TOKEN")
        self.poll_seconds = poll_seconds
        self.max_wait = max_wait  # overall limit on waiting for a human, in seconds
        self.on_pending = on_pending  # callback(action) when a human needs to look
        self._waits = set()  # one Event per approval wait in progress
        self._waits_lock = threading.Lock()

    def cancel(self):
        """Stop every approval wait in progress on this guard; those calls raise Blocked.
        Later calls are not affected."""
        with self._waits_lock:
            for ev in self._waits:
                ev.set()

    def _call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(self.url + path, data=data, method=method, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.load(r)

    def _valid(self, action, tool, action_id=None):
        """Never trust the response shape: anything unexpected blocks the tool."""
        ok = (isinstance(action, dict) and isinstance(action.get("id"), int) and not isinstance(action["id"], bool)
              and action.get("status") in STATUSES and action.get("tool") == tool
              and action.get("agent") == self.agent and action_id in (None, action["id"]))
        if not ok:
            raise _local_block(tool, "invalid-response", "gateway returned an invalid or mismatched response")
        return action

    def check(self, tool, **args):
        """Return the final action record if allowed/approved, else raise Blocked."""
        return self._check(tool, _freeze(args, tool))

    def _check(self, tool, args):
        deadline = time.monotonic() + self.max_wait
        cancelled = threading.Event()
        with self._waits_lock:
            self._waits.add(cancelled)
        try:
            with _fail_closed(tool):
                action = self._valid(self._call("POST", "/v1/actions",
                                                {"agent": self.agent, "tool": tool, "args": args}), tool)
                if action["status"] == "pending" and self.on_pending:
                    self.on_pending(action)
                while action["status"] == "pending":
                    if time.monotonic() >= deadline:
                        raise _local_block(tool, "approval-timeout", f"no human decision within {self.max_wait}s")
                    if cancelled.wait(self.poll_seconds):
                        raise _local_block(tool, "cancelled", "approval wait was cancelled")
                    action = self._valid(self._call("GET", f"/v1/actions/{action['id']}"), tool, action["id"])
        finally:
            with self._waits_lock:
                self._waits.discard(cancelled)
        if action["status"] in ("allowed", "approved"):
            return action
        raise Blocked(action)

    def execute(self, tool, **args):
        """Have the gateway run an authorized action with its own credentials; return the result.
        Denied, failed, uncertain or timed-out executions raise Blocked."""
        args = _freeze(args, tool)
        action_id = self._check(tool, args)["id"]
        key = uuid.uuid4().hex  # one key per call: a retry can never cause a second dispatch
        path, body = f"/v1/actions/{action_id}/execute", {"idempotency_key": key, "args_digest": digest(args)}
        check = f"check GET /v1/actions/{action_id}/execution"
        deadline = time.monotonic() + self.max_wait
        cancelled = threading.Event()
        with self._waits_lock:
            self._waits.add(cancelled)
        try:
            with _fail_closed(tool):
                for attempt in (1, 2):  # a retry reuses the key: the gateway dispatches at most once
                    try:
                        ex = self._call("POST", path, body)
                        break
                    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
                        if not _lost(e):
                            raise
                        if attempt == 2:
                            raise _local_block(tool, "execution-uncertain",
                                               f"gateway may have executed action {action_id}; {check}") from e
                ex = self._valid_execution(ex, tool, action_id, key)
                while ex["state"] == "running":
                    if time.monotonic() >= deadline:
                        raise _local_block(tool, "execution-timeout",
                                           f"execution not finished within {self.max_wait}s; {check}")
                    if cancelled.wait(self.poll_seconds):
                        raise _local_block(tool, "cancelled",
                                           f"wait cancelled; action {action_id} may still execute; {check}")
                    try:
                        ex = self._call("GET", f"/v1/actions/{action_id}/execution")
                    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
                        if not _lost(e):
                            raise
                        raise _local_block(tool, "execution-uncertain",
                                           f"lost the gateway while action {action_id} was running; {check}") from e
                    ex = self._valid_execution(ex, tool, action_id, key)
        finally:
            with self._waits_lock:
                self._waits.discard(cancelled)
        if ex["state"] == "succeeded":
            return ex["result"]
        raise _local_block(tool, f"execution-{ex['state']}", str(ex.get("error") or "")[:200])

    def _valid_execution(self, ex, tool, action_id, key):
        if not (isinstance(ex, dict) and type(ex.get("action_id")) is int and ex["action_id"] == action_id
                and ex.get("state") in EXEC_STATES
                and ex.get("idempotency_key") == key):
            raise _local_block(tool, "invalid-response", "gateway returned an invalid or mismatched execution")
        return ex

    def protect(self, tool=None):
        def deco(fn):
            if (inspect.iscoroutinefunction(fn) or inspect.isgeneratorfunction(fn)
                    or inspect.isasyncgenfunction(fn)):
                raise TypeError(f"ActionGuard can only protect plain synchronous functions; {fn.__name__} is "
                                "async or a generator, so its body would run after the check")
            sig = inspect.signature(fn)
            name = tool or fn.__name__

            @functools.wraps(fn)
            def wrapper(*a, **kw):
                bound = sig.bind(*a, **kw)
                bound.apply_defaults()
                snapshot = _freeze(dict(bound.arguments), name)
                self._check(name, snapshot)
                # Run on a fresh copy of the approved snapshot, not the caller's objects,
                # which may have been changed while a human was reviewing.
                approved = inspect.BoundArguments(sig, json.loads(json.dumps(snapshot)))
                return fn(*approved.args, **approved.kwargs)
            return wrapper
        return deco

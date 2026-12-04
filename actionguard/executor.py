"""Gateway-owned execution: the registry of tools the gateway runs itself, and their adapters.

Only the gateway holds the downstream credential. An adapter raises ExecutionFailed when the
downstream service definitely did not act, and ExecutionUncertain when it may have.
"""
import hashlib
import http.client
import json
from dataclasses import dataclass
from typing import Callable
from urllib.parse import quote, urlparse

TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool}
MAX_STRING = 10_000


class ExecutionFailed(Exception):
    """The downstream service did not perform the action."""


class ExecutionUncertain(Exception):
    """The downstream service may or may not have performed the action."""


@dataclass(frozen=True)
class Tool:
    name: str
    params: dict  # arg name -> "string" | "integer" | "number" | "boolean"
    required: frozenset
    run: Callable  # run(args, idempotency_key) -> result dict
    lookup: Callable  # lookup(idempotency_key) -> result dict, or None if it never happened


def canonical(args):
    return json.dumps(args, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(args):
    return hashlib.sha256(canonical(args).encode()).hexdigest()


def validate(tool, args):
    """An error message if args do not fit the tool's schema, else None."""
    unknown = set(args) - set(tool.params)
    if unknown:
        return f"unknown argument(s) for {tool.name}: {sorted(unknown)}"
    missing = tool.required - set(args)
    if missing:
        return f"missing argument(s) for {tool.name}: {sorted(missing)}"
    for name, value in args.items():
        kind = tool.params[name]
        if isinstance(value, bool) != (kind == "boolean") or not isinstance(value, TYPES[kind]):
            return f"{name} must be a {kind}"
        if isinstance(value, str) and len(value) > MAX_STRING:
            return f"{name} is longer than {MAX_STRING} characters"
    return None


class PaymentService:
    """Adapter for the payments service (actionguard.testservice is a local stand-in)."""

    def __init__(self, url, token, timeout=10.0):
        self.url = urlparse(url)
        self._token = token
        self.timeout = timeout

    def _request(self, method, path, body=None, key=None):
        """(status, body): body is None unless it is finite JSON. Connection failures before sending
        raise ExecutionFailed; anything going wrong after that raises ExecutionUncertain."""
        cls = http.client.HTTPSConnection if self.url.scheme == "https" else http.client.HTTPConnection
        conn = cls(self.url.hostname, self.url.port, timeout=self.timeout)
        try:
            try:
                conn.connect()
            except OSError as e:
                raise ExecutionFailed(f"payment service unreachable: {e}") from None
            headers = {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"}
            if key:
                headers["Idempotency-Key"] = key
            try:
                conn.request(method, self.url.path.rstrip("/") + path,
                             json.dumps(body).encode() if body is not None else None, headers)
                r = conn.getresponse()
                raw = r.read()
            except (OSError, http.client.HTTPException) as e:
                raise ExecutionUncertain(f"no usable answer from payment service: {type(e).__name__}") from None
        finally:
            conn.close()
        try:
            parsed = json.loads(raw)
            canonical(parsed)  # NaN, Infinity or 1e999 could never be digested or stored
        except (ValueError, RecursionError):
            parsed = None
        return r.status, parsed

    def run(self, args, idempotency_key):
        status, body = self._request("POST", "/payments", args, idempotency_key)
        if 400 <= status < 500:
            raise ExecutionFailed(f"payment service refused the payment: HTTP {status}")
        if status not in (200, 201) or not isinstance(body, dict):
            raise ExecutionUncertain(f"payment service answered HTTP {status}")
        return body

    def lookup(self, idempotency_key):
        status, body = self._request("GET", "/payments/" + quote(idempotency_key, safe=""))
        if status == 404:
            return None
        if status != 200 or not isinstance(body, dict):
            raise ExecutionUncertain(f"payment lookup answered HTTP {status}")
        return body


def payment_tool(url, token, timeout=10.0):
    svc = PaymentService(url, token, timeout)
    return Tool("transfer_funds", {"amount": "number", "to_account": "string", "memo": "string"},
                frozenset({"amount", "to_account"}), svc.run, svc.lookup)

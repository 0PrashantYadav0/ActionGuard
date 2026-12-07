"""A controlled local "payments" service for the gateway-owned executor. Stdlib only, in memory.

    PAYMENT_SERVICE_TOKEN=... python -m actionguard.testservice --port 8800

POST /payments (Bearer token + Idempotency-Key, body {amount, to_account, memo?}) makes one payment
per key; repeating a key returns the same record. GET /payments/<key> looks a payment up.
"""
import argparse
import hmac
import json
import os
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

KEY_RX = re.compile(r"^[A-Za-z0-9_.:-]{1,128}\Z")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _authorized(self):
        return hmac.compare_digest(self.headers.get("Authorization", "").encode(),
                                   f"Bearer {self.server.token}".encode())

    def do_GET(self):
        m = re.fullmatch(r"/payments/([^/]+)", self.path)
        if not m:
            return self._send(404, {"error": "not found"})
        if not self._authorized():
            return self._send(401, {"error": "unauthorized"})
        with self.server.lock:
            record = self.server.payments.get(unquote(m[1]))  # clients quote the key (':' -> %3A)
        return self._send(200, record) if record else self._send(404, {"error": "no such payment"})

    def do_POST(self):
        if self.path != "/payments":
            return self._send(404, {"error": "not found"})
        if not self._authorized():
            return self._send(401, {"error": "unauthorized"})
        key = self.headers.get("Idempotency-Key", "")
        if not KEY_RX.match(key):
            return self._send(400, {"error": "Idempotency-Key header required"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self._send(400, {"error": "body must be JSON"})
        amount, to, memo = body.get("amount"), body.get("to_account"), body.get("memo")
        if (not isinstance(amount, (int, float)) or isinstance(amount, bool) or amount <= 0
                or not isinstance(to, str) or not isinstance(memo, (str, type(None)))):
            return self._send(400, {"error": "need a positive amount and a to_account"})
        with self.server.lock:
            if key in self.server.payments:
                return self._send(200, self.server.payments[key])
            record = {"payment_id": len(self.server.payments) + 1, "amount": amount, "to_account": to, "memo": memo}
            self.server.payments[key] = record
        self._send(201, record)


def start(token, host="127.0.0.1", port=0):
    """Serve in a background thread. Returns (server, url); server.payments maps key -> record."""
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    server.token, server.payments, server.lock = token, {}, threading.Lock()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://{host}:{server.server_address[1]}"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="actionguard.testservice", description="Local test payments service")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8800)
    a = ap.parse_args(argv)
    token = os.environ.get("PAYMENT_SERVICE_TOKEN")
    if not token:
        sys.exit("Set PAYMENT_SERVICE_TOKEN; the service refuses to start without a token.")
    server, url = start(token, a.host, a.port)
    print(f"test payments service -> {url}", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()

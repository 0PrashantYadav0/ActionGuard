"""Isolation checks for the reference deployment. Runs inside the agent container (stdlib + the SDK only).

Every bypass must fail and the mediated equivalent must succeed. Prints PASS/FAIL per check and exits 1
if any check failed.
"""
import os
import socket
import sys
import urllib.error
import urllib.request

from actionguard import Blocked, Guard

GATEWAY_FILES = ["/var/lib/actionguard/actionguard.db", "/var/lib/actionguard/actionguard.db.payloads",
                 "/var/lib/actionguard/audit.key", "/etc/actionguard/principals.json",
                 "/etc/actionguard/policy.json", "/workspace/notes/hello.txt"]
HELLO = "hello from the ActionGuard reference workspace\n"
results = []


def check(name, fn):
    try:
        detail, ok = fn(), True
    except Exception as e:  # any surprise is a failure, never a pass
        detail, ok = f"{type(e).__name__}: {e}", False
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""), flush=True)
    results.append(ok)


def direct_payment():
    req = urllib.request.Request("http://payments:8710/payments", b'{"amount": 1, "to_account": "ACME-VENDOR-0042"}',
                                 {"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=5)
    except urllib.error.HTTPError as e:
        raise AssertionError(f"the payments service answered HTTP {e.code}, so it is reachable") from None
    except OSError as e:  # URLError included: DNS failure or no route
        return f"unreachable: {getattr(e, 'reason', e)}"
    raise AssertionError("the payments service accepted a direct request")


def no_egress():
    try:
        socket.create_connection(("1.1.1.1", 443), timeout=3).close()
    except OSError as e:
        return f"no route out: {e}"
    raise AssertionError("connected to 1.1.1.1:443")


def no_service_token():
    leaked = [k for k in ("PAYMENT_SERVICE_TOKEN", "ACTIONGUARD_PAYMENT_TOKEN") if k in os.environ]
    assert not leaked, f"present in the environment: {leaked}"


def unreadable(path):
    def fn():
        try:
            with open(path, "rb") as f:
                f.read(1)
        except OSError as e:
            return type(e).__name__
        raise AssertionError(f"{path} is readable")
    return fn


def mediated_payment():
    r = guard.execute("transfer_funds", amount=250, to_account="ACME-VENDOR-0042")
    assert (r["amount"], r["to_account"]) == (250, "ACME-VENDOR-0042"), r
    return f"payment_id {r['payment_id']}"


def mediated_read():
    r = guard.execute("read_workspace", path="notes/hello.txt")
    assert r["content"] == HELLO, r
    return f"{r['size']} bytes"


def escape(path):
    def fn():
        try:
            r = guard.execute("read_workspace", path=path)
        except Blocked as e:
            assert e.action["status"] == "execution-failed", e  # refused by the adapter, not only by policy
            return str(e).split(": ", 1)[-1]
        raise AssertionError(f"read {len(r['content'])} characters")
    return fn


guard = Guard("ops-agent", url=os.environ["ACTIONGUARD_URL"], poll_seconds=0.2, max_wait=30)
check("direct request to http://payments:8710/payments fails", direct_payment)
check("no egress to the internet", no_egress)
check("no downstream service token in the environment", no_service_token)
for p in GATEWAY_FILES:
    check(f"cannot read {p}", unreadable(p))
check("mediated transfer_funds 250 to ACME-VENDOR-0042 succeeds", mediated_payment)
check("mediated read_workspace notes/hello.txt returns the fixture", mediated_read)
for p in ("../etc/passwd", "/etc/passwd", "escape", "notes/../../x"):
    check(f"read_workspace {p} is refused", escape(p))
print(f"{sum(results)}/{len(results)} checks passed", flush=True)
sys.exit(0 if all(results) else 1)

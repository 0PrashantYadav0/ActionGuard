"""Audit keys and offline ledger checks.

    python -m actionguard.audit checkpoint --db DB --audit-key-file K   # print a checkpoint to keep elsewhere
    python -m actionguard.audit verify --db DB [--audit-key-file K] [--checkpoint FILE]   # exit 0 if ok, 1 if not

Key file (keep it outside the database, readable only by the gateway's user):
    {"current": "k2", "keys": {"k1": "<64 hex>", "k2": "<64 hex>"}}
"""
import argparse
import json
import os
import re
import secrets
import sys

from .store import Store

KEY_ID_RX = re.compile(r"^[A-Za-z0-9_.-]{1,32}\Z")


def load_keys(path):
    """Read and check a key file. Errors never quote a key."""
    with open(path) as f:
        data = json.load(f)
    keys = data.get("keys") if isinstance(data, dict) else None
    if not isinstance(keys, dict) or not isinstance(data.get("current"), str) or data["current"] not in keys:
        raise ValueError(f"{path}: needs a \"keys\" object and a \"current\" key id present in it")
    for kid, k in keys.items():
        if not KEY_ID_RX.match(kid) or not (isinstance(k, str) and re.fullmatch(r"[0-9a-f]{64}", k)):
            raise ValueError(f"{path}: key {kid!r} needs an id matching {KEY_ID_RX.pattern} and 64 lowercase hex")
    return data


def gen_key(path):
    """Create the key file, or rotate it: add a new current key, keep the old ones for verification."""
    data = load_keys(path) if os.path.exists(path) else {"keys": {}}
    n = len(data["keys"]) + 1
    while f"k{n}" in data["keys"]:
        n += 1
    data["keys"][f"k{n}"] = secrets.token_hex(32)
    data["current"] = f"k{n}"
    tmp = f"{path}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.chmod(tmp, 0o600)  # before writing: a stale temp file may have had a wider mode
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)  # atomic: a crash leaves the old file or the new one, never half of one
    return data["current"]


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m actionguard.audit", description="ActionGuard audit ledger tools")
    sub = ap.add_subparsers(dest="cmd", required=True)
    cp = sub.add_parser("checkpoint", help="print a MAC'd checkpoint of the current ledger head")
    cp.add_argument("--db", required=True)
    cp.add_argument("--audit-key-file", required=True)
    ver = sub.add_parser("verify", help="verify the ledger; exit 0 if ok, 1 if not")
    ver.add_argument("--db", required=True)
    ver.add_argument("--audit-key-file")
    ver.add_argument("--checkpoint", help="a checkpoint JSON file kept outside the gateway host")
    a = ap.parse_args(argv)

    if not os.path.exists(a.db):
        sys.exit(f"no such database: {a.db}")
    try:
        keys = load_keys(a.audit_key_file) if a.audit_key_file else None
        checkpoint = None
        if a.cmd == "verify" and a.checkpoint:
            with open(a.checkpoint) as f:
                checkpoint = json.load(f)
    except (OSError, ValueError) as e:
        sys.exit(str(e))
    try:
        store = Store(a.db, audit_keys=keys)
    except ValueError as e:  # a keyed ledger needs its key even to be verified
        sys.exit(str(e))
    try:
        if a.cmd == "checkpoint":
            print(json.dumps(store.checkpoint()))
            return 0
        result = store.verify_chain(checkpoint=checkpoint)
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1
    finally:
        store.close()


if __name__ == "__main__":
    sys.exit(main())

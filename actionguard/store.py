"""SQLite persistence: mutable action state + append-only, hash-chained audit ledger.

One connection is shared by the gateway's threads, so every statement (reads included) runs
under one re-entrant lock, and every state change commits in the same transaction as its
audit event: if the audit write fails, the state change rolls back with it.
"""
import hashlib
import json
import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS actions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            REAL NOT NULL,
    agent         TEXT NOT NULL,
    tool          TEXT NOT NULL,
    args          TEXT NOT NULL,           -- redacted copy, never the executable payload
    decision      TEXT NOT NULL,           -- allow | review | deny (engine verdict)
    status        TEXT NOT NULL,           -- allowed | denied | pending | approved | rejected | expired | revoked
    risk          INTEGER NOT NULL,
    reasons       TEXT NOT NULL,
    decided_by    TEXT,
    decided_at    REAL,
    deadline      REAL,                    -- pending only: approval must happen before this time
    policy_digest TEXT
);
CREATE TABLE IF NOT EXISTS audit (
    seq        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts         REAL NOT NULL,
    action_id  INTEGER,
    event      TEXT NOT NULL,
    data       TEXT NOT NULL,
    prev_hash  TEXT NOT NULL,
    hash       TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""
GENESIS = "0" * 64
FINAL = {"allow": "allowed", "deny": "denied", "review": "pending"}
STATUSES = ("allowed", "denied", "pending", "approved", "rejected", "expired", "revoked")


def _hash(prev, ts, action_id, event, data):
    payload = json.dumps([prev, ts, action_id, event, data], sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()  # ponytail: one lock for one SQLite file; Postgres + row locks at scale
        with self.lock:
            self.db.executescript(SCHEMA)
            cols = {r["name"] for r in self.db.execute("PRAGMA table_info(actions)")}
            for col, kind in (("deadline", "REAL"), ("policy_digest", "TEXT")):  # databases from v1.0
                if col not in cols:
                    self.db.execute(f"ALTER TABLE actions ADD COLUMN {col} {kind}")
            self.db.commit()

    def close(self):
        with self.lock:
            self.db.close()

    # --- audit ledger -------------------------------------------------------
    def _append_audit(self, action_id, event, data):
        row = self.db.execute("SELECT hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
        prev = row["hash"] if row else GENESIS
        ts = time.time()
        data = json.dumps(data, sort_keys=True)
        self.db.execute(
            "INSERT INTO audit (ts, action_id, event, data, prev_hash, hash) VALUES (?,?,?,?,?,?)",
            (ts, action_id, event, data, prev, _hash(prev, ts, action_id, event, data)))

    def log_event(self, event, data):
        with self.lock, self.db:
            self._append_audit(None, event, data)

    def verify_chain(self):
        prev = GENESIS
        count = 0
        with self.lock:
            rows = self.db.execute("SELECT * FROM audit ORDER BY seq").fetchall()
        for r in rows:
            if r["prev_hash"] != prev or r["hash"] != _hash(prev, r["ts"], r["action_id"], r["event"], r["data"]):
                return {"ok": False, "broken_at": r["seq"], "checked": count}
            prev = r["hash"]
            count += 1
        return {"ok": True, "checked": count, "head": prev}

    # --- settings (lockdown survives restarts) ------------------------------
    def lockdown(self):
        with self.lock:
            r = self.db.execute("SELECT value FROM settings WHERE key='lockdown'").fetchone()
        return bool(r and r["value"] == "1")

    def set_lockdown(self, on, by):
        """Persist the kill switch. Turning it on revokes every pending approval, atomically."""
        now = time.time()
        with self.lock, self.db:
            self.db.execute("INSERT INTO settings (key, value) VALUES ('lockdown', ?) "
                            "ON CONFLICT(key) DO UPDATE SET value=excluded.value", ("1" if on else "0",))
            self._append_audit(None, "lockdown_on" if on else "lockdown_off", {"by": by})
            ids = []
            if on:
                ids = [r["id"] for r in self.db.execute("SELECT id FROM actions WHERE status='pending'")]
                for aid in ids:
                    self.db.execute("UPDATE actions SET status='revoked', decided_by=?, decided_at=? WHERE id=?",
                                    (by, now, aid))
                    self._append_audit(aid, "revoked", {"by": by, "reason": "lockdown"})
            return [self.get(i) for i in ids]

    # --- actions ------------------------------------------------------------
    def record(self, agent, tool, args, verdict, timeout):
        now = time.time()
        deadline = now + timeout if verdict["decision"] == "review" else None
        with self.lock, self.db:
            cur = self.db.execute(
                "INSERT INTO actions (ts, agent, tool, args, decision, status, risk, reasons, deadline, policy_digest) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (now, agent, tool, json.dumps(args), verdict["decision"], FINAL[verdict["decision"]],
                 verdict["risk"], json.dumps(verdict["reasons"]), deadline, verdict.get("policy_digest")))
            aid = cur.lastrowid
            self._append_audit(aid, "evaluated", {"agent": agent, "tool": tool, "args": args, **verdict})
            return self.get(aid)

    def resolve(self, action_id, approve, by):
        """Approve/reject a pending action. Returns the row, or None if it can no longer be decided.

        The pending check, the deadline check and the lockdown check happen in the same UPDATE,
        so a racing expiry, a second reviewer or a kill switch can't produce a second transition.
        """
        status = "approved" if approve else "rejected"
        now = time.time()
        with self.lock, self.db:
            n = self.db.execute(
                "UPDATE actions SET status=?, decided_by=?, decided_at=? WHERE id=? AND status='pending' "
                "AND deadline > ? AND (? = 0 OR NOT EXISTS "
                "(SELECT 1 FROM settings WHERE key='lockdown' AND value='1'))",
                (status, by, now, action_id, now, int(approve))).rowcount
            if n:
                self._append_audit(action_id, status, {"by": by})
            return self.get(action_id) if n else None

    def backfill_deadlines(self, timeout):
        """Pending rows from older databases have no deadline: give them one from their timestamp."""
        with self.lock, self.db:
            self.db.execute("UPDATE actions SET deadline = ts + ? WHERE status='pending' AND deadline IS NULL",
                            (timeout,))

    def expire_stale(self):
        """Fail closed: pending approvals nobody answered by their deadline become 'expired' (= denied)."""
        now = time.time()
        with self.lock, self.db:
            ids = [r["id"] for r in self.db.execute(
                "SELECT id FROM actions WHERE status='pending' AND deadline <= ?", (now,))]
            for aid in ids:
                self.db.execute("UPDATE actions SET status='expired', decided_by='timeout', decided_at=? "
                                "WHERE id=?", (now, aid))
                self._append_audit(aid, "expired", {"deadline_passed": True})
            return [self.get(i) for i in ids]

    def get(self, action_id):
        with self.lock:
            r = self.db.execute("SELECT * FROM actions WHERE id=?", (action_id,)).fetchone()
        return _row(r) if r else None

    def list(self, limit=200, status=None, agent=None, before=None):
        q, where, params = "SELECT * FROM actions", [], []
        for col, op, val in (("status", "=", status), ("agent", "=", agent), ("id", "<", before)):
            if val is not None:
                where.append(f"{col} {op} ?")
                params.append(val)
        if where:
            q += " WHERE " + " AND ".join(where)
        with self.lock:
            rows = self.db.execute(q + " ORDER BY id DESC LIMIT ?", params + [limit]).fetchall()
        return [_row(r) for r in rows]

    def stats(self):
        out = {"total": 0, **{s: 0 for s in STATUSES}}
        with self.lock:
            for r in self.db.execute("SELECT status, COUNT(*) n FROM actions GROUP BY status"):
                out[r["status"]] = r["n"]
                out["total"] += r["n"]
            avg = self.db.execute("SELECT AVG(risk) FROM actions").fetchone()[0]
            out["agents"] = self.db.execute("SELECT COUNT(DISTINCT agent) FROM actions").fetchone()[0]
        out["avg_risk"] = round(avg or 0, 1)
        return out


def _row(r):
    d = dict(r)
    d["args"] = json.loads(d["args"])
    d["reasons"] = json.loads(d["reasons"])
    return d

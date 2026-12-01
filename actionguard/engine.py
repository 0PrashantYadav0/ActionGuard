"""Policy engine: turns a proposed agent action into allow / review / deny.

Evaluation order (first two short-circuit):
  1. Lockdown (kill switch) on          -> deny
  2. Agent over its rate limit          -> deny
  3. Every matching rule contributes its effect and risk
  4. Decision = strictest effect matched (default_decision if none matched)
  5. Risk >= deny_threshold -> deny; risk >= review_threshold -> at least review
"""
import fnmatch
import hashlib
import json
import math
import re
import threading
import time
from collections import defaultdict, deque

STRICTNESS = {"allow": 0, "review": 1, "deny": 2}
EFFECTS = set(STRICTNESS) | {"flag"}  # flag = adds risk, no decision of its own
POLICY_KEYS = {"name", "description", "default_decision", "review_threshold", "deny_threshold",
               "approval_timeout_seconds", "rate_limit", "redact_fields", "rules"}
RULE_KEYS = {"id", "description", "tool", "when", "above", "effect", "risk"}


class PolicyError(ValueError):
    pass


def _is_num(v):
    try:
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    except OverflowError:  # an int too large for a float
        return False


def _need(ok, msg):
    if not ok:
        raise PolicyError(msg)


class Policy:
    """A fully validated, immutable policy. Invalid input fails here, never during evaluation."""

    def __init__(self, data):
        _need(isinstance(data, dict), "policy must be a JSON object")
        unknown = set(data) - POLICY_KEYS
        _need(not unknown, f"unknown policy field(s): {sorted(unknown)}")
        self.name = data.get("name", "unnamed")
        _need(isinstance(self.name, str) and self.name, "name must be a non-empty string")
        self.default_decision = data.get("default_decision", "review")
        _need(self.default_decision in STRICTNESS, f"default_decision must be one of {list(STRICTNESS)}")

        self.review_threshold = data.get("review_threshold", 50)
        self.deny_threshold = data.get("deny_threshold", 90)
        for key, v in (("review_threshold", self.review_threshold), ("deny_threshold", self.deny_threshold)):
            _need(_is_num(v) and 0 <= v <= 100, f"{key} must be a number from 0 to 100, got {v!r}")
        _need(self.review_threshold <= self.deny_threshold, "review_threshold must be <= deny_threshold")

        self.approval_timeout = data.get("approval_timeout_seconds", 120)
        _need(_is_num(self.approval_timeout) and self.approval_timeout > 0,
              f"approval_timeout_seconds must be a positive number, got {self.approval_timeout!r}")

        rl = data.get("rate_limit", {})
        _need(isinstance(rl, dict) and set(rl) <= {"max_actions", "window_seconds"},
              "rate_limit must be an object with max_actions and window_seconds")
        self.rate_max = rl.get("max_actions", 20)
        self.rate_window = rl.get("window_seconds", 10)
        _need(isinstance(self.rate_max, int) and not isinstance(self.rate_max, bool) and self.rate_max > 0,
              f"rate_limit.max_actions must be a positive integer, got {self.rate_max!r}")
        _need(_is_num(self.rate_window) and self.rate_window > 0,
              f"rate_limit.window_seconds must be a positive number, got {self.rate_window!r}")

        self.redact_fields = data.get("redact_fields", [])
        _need(isinstance(self.redact_fields, list) and all(isinstance(f, str) and f for f in self.redact_fields),
              "redact_fields must be a list of field names")

        rules = data.get("rules", [])
        _need(isinstance(rules, list), "rules must be a list")
        self.rules = [self._compile(r, i) for i, r in enumerate(rules)]
        ids = [r["id"] for r in self.rules]
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        _need(not dupes, f"duplicate rule id(s): {dupes}")

        self.raw = data
        canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
        self.digest = hashlib.sha256(canonical.encode()).hexdigest()

    @staticmethod
    def _compile(rule, index):
        _need(isinstance(rule, dict), f"rule #{index} must be an object")
        rid = rule.get("id")
        _need(isinstance(rid, str) and rid.strip(), f"rule #{index}: id must be a non-empty string")
        unknown = set(rule) - RULE_KEYS
        _need(not unknown, f"rule {rid}: unknown field(s) {sorted(unknown)}")
        _need("tool" in rule and "effect" in rule, f"rule {rid}: 'tool' and 'effect' are required")
        _need(rule["effect"] in EFFECTS, f"rule {rid}: bad effect {rule['effect']!r}")
        tools = rule["tool"] if isinstance(rule["tool"], list) else [rule["tool"]]
        _need(tools and all(isinstance(t, str) and t for t in tools),
              f"rule {rid}: tool must be a non-empty string or list of strings")
        _need(isinstance(rule.get("description", ""), str), f"rule {rid}: description must be a string")

        risk = rule.get("risk", 0)
        _need(isinstance(risk, int) and not isinstance(risk, bool) and 0 <= risk <= 100,
              f"rule {rid}: risk must be an integer from 0 to 100, got {risk!r}")

        when = rule.get("when", {})
        _need(isinstance(when, dict) and all(isinstance(p, str) for p in when.values()),
              f"rule {rid}: when must map field names to regex strings")
        try:
            when = {f: re.compile(p, re.I) for f, p in when.items()}
        except re.error as e:
            raise PolicyError(f"rule {rid}: bad regex: {e}") from e

        above = rule.get("above", {})
        _need(isinstance(above, dict) and all(_is_num(v) for v in above.values()),
              f"rule {rid}: above must map field names to finite numbers")
        return {"id": rid, "description": rule.get("description", ""), "tools": tools,
                "effect": rule["effect"], "risk": risk, "when": when, "above": above}

    @classmethod
    def load(cls, path):
        def no_constants(c):
            raise PolicyError(f"non-finite number {c} is not allowed in a policy")
        with open(path) as f:
            try:
                return cls(json.load(f, parse_constant=no_constants))
            except json.JSONDecodeError as e:
                raise PolicyError(f"policy is not valid JSON: {e}") from e


def _rule_matches(rule, tool, args):
    if not any(fnmatch.fnmatch(tool, t) for t in rule["tools"]):
        return False
    for field, rx in rule["when"].items():
        value = json.dumps(args, sort_keys=True) if field == "*" else args.get(field)
        if value is None or not rx.search(str(value)):
            return False
    for field, limit in rule["above"].items():
        try:
            if float(args.get(field)) <= limit:  # NaN compares False, so it escalates (fail-safe)
                return False
        except (TypeError, ValueError, OverflowError):
            return False
    return True


class Engine:
    def __init__(self, policy):
        self.policy = policy
        self.lockdown = False
        self._recent = defaultdict(deque)  # agent -> timestamps of recent actions
        self._lock = threading.Lock()

    def _over_rate_limit(self, agent, now, p):
        # ponytail: in-memory per-process window; move to Redis if the gateway is scaled out
        with self._lock:
            q = self._recent[agent]
            while q and now - q[0] > p.rate_window:
                q.popleft()
            q.append(now)
            return len(q) > p.rate_max

    def evaluate(self, agent, tool, args, now=None, policy=None):
        now = time.time() if now is None else now
        p = policy or self.policy  # one snapshot for the whole evaluation, even if a reload swaps it mid-way
        if self.lockdown:
            return _result("deny", 100, [_reason("lockdown", "deny", 100, "Global kill switch is engaged")], p)
        if self._over_rate_limit(agent, now, p):
            return _result("deny", 100, [_reason("rate-limit", "deny", 100,
                f"More than {p.rate_max} actions in {p.rate_window}s — possible runaway loop")], p)

        matched = [r for r in p.rules if _rule_matches(r, tool, args)]
        reasons = [_reason(r["id"], r["effect"], r["risk"], r["description"]) for r in matched]
        effects = [r["effect"] for r in matched if r["effect"] != "flag"]
        decision = max(effects, key=STRICTNESS.get) if effects else p.default_decision
        if not effects:
            reasons.append(_reason("default", p.default_decision, 0,
                                   "No rule decides this action; policy default applies"))
        risk = min(100, sum(r["risk"] for r in matched))
        if risk >= p.deny_threshold:
            decision = "deny"
        elif risk >= p.review_threshold and decision == "allow":
            decision = "review"
        return _result(decision, risk, reasons, p)


def _reason(rule, effect, risk, description):
    return {"rule": rule, "effect": effect, "risk": risk, "description": description}


def _result(decision, risk, reasons, policy):
    return {"decision": decision, "risk": risk, "reasons": reasons, "policy_digest": policy.digest}

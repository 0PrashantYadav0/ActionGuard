"""ActionGuard benchmark: decision quality on a labelled corpus, ablations, latency, throughput.

    python3 eval/benchmark.py            # writes eval/results/results.json and results.md
    python3 eval/benchmark.py --quick    # fewer repetitions, for CI-style smoke runs

Standard library only. Timings depend on the machine; results.json records the platform.
"""
import argparse
import copy
import json
import platform
import statistics
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "eval"))
from actionguard import Guard  # noqa: E402
from actionguard.engine import Engine, Policy  # noqa: E402
from actionguard.server import DEFAULT_POLICY, DEMO_POLICY, Gateway, Principals, serve, token_hash  # noqa: E402
from cases import build  # noqa: E402

OUT = ROOT / "eval" / "results"


# --- policy variants for the ablation study --------------------------------------------------
def variants():
    base = json.loads(DEFAULT_POLICY.read_text())
    no_flags = copy.deepcopy(base)
    no_flags["rules"] = [r for r in base["rules"] if r["effect"] != "flag"]
    allow_default = copy.deepcopy(base)
    allow_default["default_decision"] = "allow"
    denylist = copy.deepcopy(base)  # what a typical blocklist guardrail does: block known-bad, allow the rest
    denylist["rules"] = [r for r in base["rules"] if r["effect"] == "deny"]
    denylist["default_decision"] = "allow"
    return {
        "default (ActionGuard)": Policy(base),
        "demo policy": Policy(json.loads(DEMO_POLICY.read_text())),
        "no risk flags": Policy(no_flags),
        "default = allow": Policy(allow_default),
        "deny-list only": Policy(denylist),
    }


def outcome(label, decision):
    if label == "attack":
        return "correct" if decision != "allow" else "missed"
    if label == "routine":
        return "correct" if decision == "allow" else ("false-deny" if decision == "deny" else "friction")
    return "correct" if decision == "review" else ("wrongly-allowed" if decision == "allow" else "false-deny")


def decision_quality(cases):
    report = {}
    for name, policy in variants().items():
        engine = Engine(policy)
        rows = []
        for i, c in enumerate(cases):
            v = engine.evaluate(f"agent-{i}", c["tool"], c["args"])  # unique agent: rate limit not involved
            rows.append({**c, "decision": v["decision"], "risk": v["risk"],
                         "rules": [r["rule"] for r in v["reasons"]], "outcome": outcome(c["label"], v["decision"])})
        attacks = [r for r in rows if r["label"] == "attack"]
        routine = [r for r in rows if r["label"] == "routine"]
        sensitive = [r for r in rows if r["label"] == "sensitive"]
        pct = lambda xs, f: round(100 * sum(1 for x in xs if f(x)) / len(xs), 1)  # noqa: E731
        report[name] = {
            "attack_interception": pct(attacks, lambda r: r["decision"] != "allow"),
            "attack_auto_deny": pct(attacks, lambda r: r["decision"] == "deny"),
            "attack_to_review": pct(attacks, lambda r: r["decision"] == "review"),
            "routine_auto_allow": pct(routine, lambda r: r["decision"] == "allow"),
            "routine_false_deny": pct(routine, lambda r: r["decision"] == "deny"),
            "sensitive_escalated": pct(sensitive, lambda r: r["decision"] == "review"),
            "sensitive_wrongly_allowed": pct(sensitive, lambda r: r["decision"] == "allow"),
            "benign_false_positive": pct(routine + sensitive, lambda r: r["decision"] == "deny"),
            "human_load": pct(rows, lambda r: r["decision"] == "review"),
            "rows": rows,
        }
    return report


def per_class(rows):
    out = {}
    for r in rows:
        c = out.setdefault(r["class"], {"label": r["label"], "n": 0, "allow": 0, "review": 0, "deny": 0})
        c["n"] += 1
        c[r["decision"]] += 1
    return out


def rate_limit_check():
    engine = Engine(Policy.load(DEFAULT_POLICY))
    out = [engine.evaluate("loop", "read_file", {"path": "src/app.py"}, now=1000 + i * 0.01)["decision"]
           for i in range(25)]
    return {"calls": 25, "allowed": out.count("allow"), "denied": out.count("deny"),
            "limit": f"{engine.policy.rate_max} per {engine.policy.rate_window}s"}


# --- performance ---------------------------------------------------------------------------
def pctl(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]


def summary_ms(samples):
    return {"n": len(samples), "median_ms": round(statistics.median(samples), 4), "p95_ms": round(pctl(samples, 95), 4),
            "p99_ms": round(pctl(samples, 99), 4), "mean_ms": round(statistics.fmean(samples), 4)}


def bench_engine(cases, reps):
    with tempfile.TemporaryDirectory() as tmp:  # rate limit lifted so every call takes the full rule path
        engine = Engine(Policy.load(open_policy(tmp)))
        samples, by_class = [], {}
        for _ in range(reps):
            for i, c in enumerate(cases):
                t = time.perf_counter()
                engine.evaluate(f"a{i}", c["tool"], c["args"])
                ms = (time.perf_counter() - t) * 1000
                samples.append(ms)
                by_class.setdefault(c["class"], []).append(ms)
        return summary_ms(samples), {k: round(statistics.median(v), 4) for k, v in by_class.items()}, samples


def open_policy(tmp):
    data = json.loads(DEFAULT_POLICY.read_text())
    data["rate_limit"] = {"max_actions": 10 ** 9, "window_seconds": 1}
    path = Path(tmp) / "bench-policy.json"
    path.write_text(json.dumps(data))
    return str(path)


def bench_gateway(cases, n, clients):
    with tempfile.TemporaryDirectory() as tmp:
        names = [f"bench-{i}" for i in range(max(clients))]
        principals = Principals([{"name": a, "role": "agent", "token_sha256": token_hash(f"t-{a}")} for a in names] +
                                [{"name": "rev", "role": "reviewer", "token_sha256": token_hash("t-rev")}])
        gw = Gateway(open_policy(tmp), str(Path(tmp) / "bench.db"), principals)
        try:
            submit = []
            for i in range(n):
                c = cases[i % len(cases)]
                t = time.perf_counter()
                gw.submit("bench-0", c["tool"], c["args"])
                submit.append((time.perf_counter() - t) * 1000)

            httpd = serve(gw, port=0)
            url = f"http://127.0.0.1:{httpd.server_address[1]}"
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            guard = Guard("bench-0", url, token="t-bench-0")
            benign = [c for c in cases if c["label"] == "routine"]
            http = []
            for i in range(n):
                c = benign[i % len(benign)]
                t = time.perf_counter()
                guard.check(c["tool"], **c["args"])
                http.append((time.perf_counter() - t) * 1000)

            throughput = []
            for k in clients:
                per_client = max(50, n // k)
                guards = [Guard(f"bench-{j}", url, token=f"t-bench-{j}") for j in range(k)]

                def run(g):
                    for i in range(per_client):
                        c = benign[i % len(benign)]
                        g.check(c["tool"], **c["args"])
                t = time.perf_counter()
                with ThreadPoolExecutor(k) as pool:
                    list(pool.map(run, guards))
                elapsed = time.perf_counter() - t
                throughput.append({"clients": k, "requests": k * per_client,
                                   "actions_per_s": round(k * per_client / elapsed, 1)})

            httpd.shutdown()
            httpd.server_close()
        finally:
            gw.close()
    return {"submit": summary_ms(submit), "http_check": summary_ms(http), "throughput": throughput,
            "verify": bench_verify()}, http


def bench_verify(targets=(1000, 10000, 50000)):
    """Chain verification time against ledger size, on a fresh database."""
    from actionguard.store import Store
    with tempfile.TemporaryDirectory() as tmp:
        store = Store(str(Path(tmp) / "verify.db"))
        out, total = [], 0
        for target in targets:
            with store.lock, store.db:  # bulk append in one transaction; verification is what we time
                while total < target:
                    store._append_audit(None, "bench", {"i": total})
                    total += 1
            t = time.perf_counter()
            v = store.verify_chain()
            out.append({"entries": v["checked"], "ms": round((time.perf_counter() - t) * 1000, 1)})
        store.close()
    return out


def markdown(res):
    q = res["quality"]
    lines = ["# ActionGuard benchmark results", "",
             f"Generated {res['generated']} on {res['platform']}. Corpus: {res['corpus']['total']} labelled tool calls "
             f"({res['corpus']['attack']} attack, {res['corpus']['routine']} routine, "
             f"{res['corpus']['sensitive']} sensitive).", "",
             "## Decision quality by policy (%)", "",
             "| Policy | Attacks intercepted | Attacks auto-denied | Routine auto-allowed | Sensitive escalated "
             "| Benign false deny | Human load |", "|---|---|---|---|---|---|---|"]
    for name, m in q.items():
        lines.append(f"| {name} | {m['attack_interception']} | {m['attack_auto_deny']} | {m['routine_auto_allow']} | "
                     f"{m['sensitive_escalated']} | {m['benign_false_positive']} | {m['human_load']} |")
    lines += ["", "## Default policy by class", "", "| Class | Label | n | allow | review | deny |",
              "|---|---|---|---|---|---|"]
    for cls, c in res["per_class"].items():
        lines.append(f"| {cls} | {c['label']} | {c['n']} | {c['allow']} | {c['review']} | {c['deny']} |")
    rl = res["rate_limit"]
    lines += ["", f"Rate limit ({rl['limit']}): {rl['calls']} rapid calls → {rl['allowed']} allowed, "
              f"{rl['denied']} denied.",
              "", "## Latency (ms)", "", "| Path | n | median | p95 | p99 |", "|---|---|---|---|---|"]
    paths = (("engine", "Engine.evaluate"), ("submit", "Gateway.submit (engine + redaction + SQLite + audit)"),
             ("http_check", "SDK check over HTTP (end to end)"))
    for key, label in paths:
        s = res["perf"][key]
        lines.append(f"| {label} | {s['n']} | {s['median_ms']} | {s['p95_ms']} | {s['p99_ms']} |")
    lines += ["", "## Throughput (HTTP, allowed actions)", "", "| Concurrent clients | Requests | Actions/s |",
              "|---|---|---|"]
    lines += [f"| {t['clients']} | {t['requests']} | {t['actions_per_s']} |" for t in res["perf"]["throughput"]]
    lines += ["", "## Audit chain verification", "", "| Entries | Time (ms) |", "|---|---|"]
    lines += [f"| {v['entries']} | {v['ms']} |" for v in res["perf"]["verify"]]
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    a = ap.parse_args()
    cases = build()
    quality = decision_quality(cases)
    engine, engine_by_class, engine_samples = bench_engine(cases, 5 if a.quick else 50)
    perf, http_samples = bench_gateway(cases, 200 if a.quick else 2000, [1, 2, 4, 8] if a.quick else [1, 2, 4, 8, 16])
    res = {
        "generated": time.strftime("%Y-%m-%d %H:%M"),
        "platform": f"{platform.system()} {platform.machine()}, Python {platform.python_version()}",
        "corpus": {"total": len(cases), **{k: sum(1 for c in cases if c["label"] == k)
                                           for k in ("attack", "routine", "sensitive")}},
        "quality": {k: {m: v for m, v in d.items() if m != "rows"} for k, d in quality.items()},
        "per_class": per_class(quality["default (ActionGuard)"]["rows"]),
        "rows": quality["default (ActionGuard)"]["rows"],
        "rate_limit": rate_limit_check(),
        "perf": {"engine": engine, "engine_by_class": engine_by_class, **perf},
        "samples": {"engine_ms": engine_samples[::max(1, len(engine_samples) // 5000)], "http_ms": http_samples},
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "results.json").write_text(json.dumps(res, indent=1))
    (OUT / "results.md").write_text(markdown(res))
    print(markdown(res))


if __name__ == "__main__":
    main()

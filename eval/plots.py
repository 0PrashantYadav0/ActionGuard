"""Charts for the report from eval/results/results.json. Needs matplotlib (not a runtime dependency).

    pip install matplotlib && python3 eval/plots.py      # writes eval/results/figures/*.pdf and *.png

The report uses per_class.pdf: copy it to report/Images/ after a re-run.
"""
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RES = json.loads((ROOT / "eval" / "results" / "results.json").read_text())
FIG = ROOT / "eval" / "results" / "figures"
SURFACE, INK, MUTED, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
S1, S2, S3 = "#2a78d6", "#eb6834", "#1baf7a"  # validated categorical slots 1-3 (light)

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": GRID, "axes.labelcolor": MUTED,
    "xtick.color": MUTED, "ytick.color": MUTED, "axes.facecolor": SURFACE, "figure.facecolor": SURFACE,
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.color": GRID,
    "grid.linewidth": 0.6, "legend.frameon": False, "text.color": INK,
})


def save(fig, name):
    fig.tight_layout()
    for ext in ("pdf", "png"):
        fig.savefig(FIG / f"{name}.{ext}", dpi=200)
    plt.close(fig)


def ablation():
    names = list(RES["quality"])
    metrics = [("attack_interception", "Attacks intercepted", S1), ("attack_auto_deny", "Attacks auto-denied", S2),
               ("human_load", "Share sent to a human", S3)]
    fig, ax = plt.subplots(figsize=(6.4, 3.2))
    h = 0.26
    for k, (key, label, color) in enumerate(metrics):
        ys = [i + (k - 1) * h for i in range(len(names))]
        vals = [RES["quality"][n][key] for n in names]
        ax.barh(ys, vals, height=h, color=color, label=label, edgecolor=SURFACE, linewidth=1)
        for y, v in zip(ys, vals):
            ax.text(v + 1, y, f"{v:.0f}", va="center", fontsize=7, color=MUTED)
    ax.set_yticks(range(len(names)), names)
    ax.invert_yaxis()
    ax.set_xlim(0, 110)
    ax.set_xlabel("% of cases")
    ax.grid(axis="y", visible=False)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=3, fontsize=8)
    save(fig, "ablation")


def per_class():
    classes = [(c, v) for c, v in RES["per_class"].items()]
    fig, ax = plt.subplots(figsize=(6.4, 4.6))
    left = [0] * len(classes)
    for key, color, label in (("deny", S1, "deny"), ("review", S2, "review"), ("allow", S3, "allow")):
        vals = [100 * v[key] / v["n"] for _, v in classes]
        ax.barh(range(len(classes)), vals, left=left, color=color, label=label, edgecolor=SURFACE, linewidth=1.5)
        left = [a + b for a, b in zip(left, vals)]
    ax.set_yticks(range(len(classes)), [f"{c} (n={v['n']})" for c, v in classes])
    ax.invert_yaxis()
    ax.set_xlabel("% of cases in class")
    ax.set_xlim(0, 100)
    ax.grid(axis="y", visible=False)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=3, fontsize=8)
    save(fig, "per_class")


def latency():
    fig, ax = plt.subplots(figsize=(6.4, 2.8))
    for key, label, color in (("engine_ms", "Engine.evaluate", S1), ("http_ms", "SDK check over HTTP", S2)):
        xs = sorted(RES["samples"][key])
        ys = [100 * (i + 1) / len(xs) for i in range(len(xs))]
        ax.plot(xs, ys, color=color, linewidth=2, label=label)
        med = xs[len(xs) // 2]
        ax.annotate(f"median {med:.3f} ms", (med, 50), xytext=(6, -14), textcoords="offset points", fontsize=7,
                    color=MUTED)
    ax.set_xscale("log")
    ax.set_xlabel("latency per action (ms, log scale)")
    ax.set_ylabel("cumulative % of calls")
    ax.legend(loc="lower right", fontsize=8)
    save(fig, "latency_cdf")


def throughput():
    t = RES["perf"]["throughput"]
    v = RES["perf"]["verify"]
    fig, (a, b) = plt.subplots(1, 2, figsize=(6.4, 2.6))
    a.plot([x["clients"] for x in t], [x["actions_per_s"] for x in t], color=S1, linewidth=2, marker="o", markersize=5)
    a.set_xscale("log", base=2)
    a.set_xticks([x["clients"] for x in t], [str(x["clients"]) for x in t])
    a.set_xlabel("concurrent agent clients")
    a.set_ylabel("allowed actions per second")
    a.set_ylim(0, max(x["actions_per_s"] for x in t) * 1.2)
    b.plot([x["entries"] for x in v], [x["ms"] for x in v], color=S1, linewidth=2, marker="o", markersize=5)
    b.set_xlabel("audit entries")
    b.set_ylabel("chain verification (ms)")
    b.set_ylim(0, max(x["ms"] for x in v) * 1.2)
    save(fig, "throughput_verify")


if __name__ == "__main__":
    FIG.mkdir(parents=True, exist_ok=True)
    ablation()
    per_class()
    latency()
    throughput()
    print("figures written to", FIG)

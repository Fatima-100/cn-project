"""Results aggregation and plotting pipeline (Owner: Member C, Task C6).

Turns raw runs under ``results/<exp>/<config>/<seed>/`` into report-ready tables and figures.

For every config directory it reads each seed's ``summary.json`` (written by loadgen/launcher.py
or by the experiment scripts), flattens the numbers (``submit_ms.p95``, ``jain_submit``...), and
reports mean and 95% confidence interval across seeds using Student's t
(t = 2.776 for n = 5 seeds, i.e. 4 degrees of freedom).

Outputs (default ``results/<exp>/_processed/``):
    aggregate.csv   one row per (config, metric): n, mean, std, ci95_low, ci95_high
    aggregate.md    Markdown table of the headline metrics (paste into the report)
    cdf_<metric>.png        CDF of per-client latency pooled over seeds (needs clients.csv)
    bars_<metric>.png       mean +/- 95% CI per config
    timeseries_<col>.png    1 Hz metrics.csv curves of seed 1 per config

Usage:
    python experiments/process.py results/E1_concurrency
    python experiments/process.py results/E1_concurrency --metrics submit_ms.p95 jain_submit
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import statistics
from pathlib import Path
from typing import Any

# Two-sided 95% critical values of Student's t, by degrees of freedom.
T95 = {
    1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262,
    10: 2.228, 11: 2.201, 12: 2.179, 13: 2.160, 14: 2.145, 15: 2.131, 16: 2.120, 17: 2.110,
    18: 2.101, 19: 2.093, 20: 2.086, 25: 2.060, 30: 2.042,
}
DEFAULT_METRICS = [
    "ok", "failed", "retries", "busy", "login_ms.p95", "login_ms.p99", "submit_ms.p95",
    "submit_ms.p99", "jain_submit", "wall_s",
    "save_ms.p99",
]


def t_critical(df: int) -> float:
    """Student's t for 95% two-sided; nearest tabulated df at or below, 1.96 for large df."""
    if df < 1:
        return float("nan")
    if df > 30:
        return 1.96
    keys = [k for k in T95 if k <= df]
    return T95[max(keys)]


def mean_ci95(values: list[float]) -> dict[str, float]:
    """Mean, sample std and 95% CI (Student's t) of the per-seed values."""
    n = len(values)
    if n == 0:
        return {"n": 0, "mean": float("nan"), "std": float("nan"),
                "ci95_low": float("nan"), "ci95_high": float("nan")}
    mean = sum(values) / n
    if n == 1:
        return {"n": 1, "mean": mean, "std": 0.0, "ci95_low": mean, "ci95_high": mean}
    std = statistics.stdev(values)
    half = t_critical(n - 1) * std / math.sqrt(n)
    return {"n": n, "mean": mean, "std": std, "ci95_low": mean - half, "ci95_high": mean + half}


def flatten(d: dict[str, Any], prefix: str = "") -> dict[str, float]:
    """{'a': {'b': 1}} -> {'a.b': 1}; keeps only numbers (bools become 0/1)."""
    out: dict[str, float] = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(flatten(v, key + "."))
        elif isinstance(v, bool):
            out[key] = float(v)
        elif isinstance(v, (int, float)) and not math.isnan(v):
            out[key] = float(v)
    return out


def load_config_dir(cfg_dir: Path) -> dict[str, list[float]]:
    """metric name -> one value per seed, for results/<exp>/<config>/<seed>/summary.json."""
    per_metric: dict[str, list[float]] = {}
    for seed_dir in sorted(p for p in cfg_dir.iterdir() if p.is_dir()):
        f = seed_dir / "summary.json"
        if not f.exists():
            f = seed_dir / "results.json"
        if not f.exists():
            continue
        for k, v in flatten(json.loads(f.read_text(encoding="utf-8"))).items():
            per_metric.setdefault(k, []).append(v)
    return per_metric


def _cfg_dirs(exp_dir: Path) -> list[Path]:
    return sorted(p for p in exp_dir.iterdir() if p.is_dir() and not p.name.startswith("_"))


def aggregate(exp_dir: Path) -> dict[str, dict[str, dict[str, float]]]:
    """config -> metric -> mean/CI stats."""
    out: dict[str, dict[str, dict[str, float]]] = {}
    for cfg_dir in _cfg_dirs(exp_dir):
        metrics = load_config_dir(cfg_dir)
        if metrics:
            out[cfg_dir.name] = {m: mean_ci95(v) for m, v in metrics.items()}
    return out


def write_tables(agg: dict[str, Any], out_dir: Path, headline: list[str]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "aggregate.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["config", "metric", "n", "mean", "std", "ci95_low", "ci95_high"])
        for cfg, metrics in agg.items():
            for m, s in sorted(metrics.items()):
                w.writerow([cfg, m, s["n"], s["mean"], s["std"], s["ci95_low"], s["ci95_high"]])
    lines = ["| Config | " + " | ".join(headline) + " |",
             "|---|" + "---|" * len(headline)]
    for cfg, metrics in agg.items():
        cells = []
        for m in headline:
            s = metrics.get(m)
            if s is None:
                cells.append("-")
            else:
                half = (s["ci95_high"] - s["ci95_low"]) / 2
                cells.append(f"{s['mean']:.2f} +/- {half:.2f}")
        lines.append(f"| {cfg} | " + " | ".join(cells) + " |")
    lines.append("")
    lines.append("Values are mean +/- 95% CI half-width over seeds (Student's t).")
    (out_dir / "aggregate.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _plt():
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        plt.rcParams.update({"figure.figsize": (6.4, 4.0), "axes.grid": True, "grid.alpha": 0.3,
                             "axes.spines.top": False, "axes.spines.right": False})
        return plt
    except ImportError:
        print("matplotlib not installed: skipping plots (pip install matplotlib)")
        return None


def plot_bars(agg: dict[str, Any], metric: str, out_dir: Path) -> None:
    plt = _plt()
    if plt is None:
        return
    cfgs = [c for c in agg if metric in agg[c]]
    if not cfgs:
        return
    means = [agg[c][metric]["mean"] for c in cfgs]
    errs = [(agg[c][metric]["ci95_high"] - agg[c][metric]["ci95_low"]) / 2 for c in cfgs]
    fig, ax = plt.subplots()
    ax.bar(range(len(cfgs)), means, yerr=errs, capsize=4, color="#3b6ea5")
    ax.set_xticks(range(len(cfgs)), cfgs, rotation=30, ha="right")
    ax.set_ylabel(metric)
    ax.set_title(f"{metric} (mean, 95% CI)")
    fig.tight_layout()
    fig.savefig(out_dir / f"bars_{metric.replace('.', '_')}.png", dpi=150)
    plt.close(fig)


def plot_cdf(exp_dir: Path, column: str, out_dir: Path) -> None:
    """CDF of a clients.csv column, pooled over all seeds, one line per config."""
    plt = _plt()
    if plt is None:
        return
    fig, ax = plt.subplots()
    drew = False
    for cfg_dir in _cfg_dirs(exp_dir):
        vals: list[float] = []
        for f in cfg_dir.glob("*/clients.csv"):
            with f.open(encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    if row.get(column) not in (None, ""):
                        vals.append(float(row[column]))
        if vals:
            vals.sort()
            ax.step(vals, [(i + 1) / len(vals) for i in range(len(vals))], where="post",
                    label=cfg_dir.name)
            drew = True
    if drew:
        ax.set_xlabel(column)
        ax.set_ylabel("fraction of clients")
        ax.set_title(f"CDF of {column}")
        ax.legend(fontsize=8)
        fig.tight_layout()
        fig.savefig(out_dir / f"cdf_{column}.png", dpi=150)
    plt.close(fig)


def plot_timeseries(exp_dir: Path, column: str, out_dir: Path) -> None:
    plt = _plt()
    if plt is None:
        return
    fig, ax = plt.subplots()
    drew = False
    for cfg_dir in _cfg_dirs(exp_dir):
        files = sorted(cfg_dir.glob("*/metrics.csv"))
        if not files:
            continue
        with files[0].open(encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        if rows and column in rows[0]:
            ax.plot([float(r["t_s"]) for r in rows], [float(r[column] or 0) for r in rows],
                    label=cfg_dir.name)
            drew = True
    if drew:
        ax.set_xlabel("time (s)")
        ax.set_ylabel(column)
        ax.legend(fontsize=8)
        fig.tight_layout()
        fig.savefig(out_dir / f"timeseries_{column}.png", dpi=150)
    plt.close(fig)


def plot_scaling(agg: dict[str, Any], metric: str, out_dir: Path) -> None:
    """Metric vs number of clients, one line per server, for configs named <server>_n<N>."""
    plt = _plt()
    if plt is None:
        return
    series: dict[str, list[tuple[int, float, float]]] = {}
    for cfg, metrics in agg.items():
        m = re.fullmatch(r"(.+)_n(\d+)", cfg)
        if m and metric in metrics:
            s = metrics[metric]
            half = (s["ci95_high"] - s["ci95_low"]) / 2
            series.setdefault(m.group(1), []).append((int(m.group(2)), s["mean"], half))
    if not series:
        return
    fig, ax = plt.subplots()
    for name, pts in sorted(series.items()):
        pts.sort()
        ax.errorbar([p[0] for p in pts], [p[1] for p in pts], yerr=[p[2] for p in pts],
                    marker="o", capsize=3, label=name)
    ax.set_xlabel("concurrent clients")
    ax.set_ylabel(metric)
    ax.set_title(f"{metric} vs load (mean, 95% CI)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(out_dir / f"scaling_{metric.replace('.', '_')}.png", dpi=150)
    plt.close(fig)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Aggregate seeds into tables and plots (Task C6)")
    ap.add_argument("exp_dir", help="e.g. results/E1_concurrency")
    ap.add_argument("--metrics", nargs="*", default=DEFAULT_METRICS)
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    exp_dir = Path(a.exp_dir)
    out_dir = Path(a.out) if a.out else exp_dir / "_processed"
    agg = aggregate(exp_dir)
    if not agg:
        raise SystemExit(f"no summary.json files found under {exp_dir}")
    write_tables(agg, out_dir, a.metrics)
    for m in a.metrics:
        plot_bars(agg, m, out_dir)
        plot_scaling(agg, m, out_dir)
    for col in ("login_ms", "submit_ms", "connect_ms"):
        plot_cdf(exp_dir, col, out_dir)
    plot_timeseries(exp_dir, "clients_ok", out_dir)
    print(f"wrote {out_dir}/aggregate.csv, aggregate.md and figures")


if __name__ == "__main__":
    main()

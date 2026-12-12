"""Member B helper: turn E3 and E5 raw results into Markdown tables for the report.

    python experiments/summarize_b.py            # reads ./results
    python experiments/summarize_b.py --root results

E3: mean +/- 95% CI (Student t) over seeds for SUBMIT p50/p95/p99 and Jain's index.
E5: one row per seed with lost / duplicated answers and recovery time.
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

T95 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262}


def ci(values: list[float]) -> str:
    n = len(values)
    if n < 2:
        return f"{values[0]:.2f}" if values else "n/a"
    half = T95.get(n - 1, 1.96) * statistics.stdev(values) / n**0.5
    return f"{statistics.fmean(values):.2f} ± {half:.2f}"


def load(root: Path, exp: str) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for f in sorted((root / exp).glob("*/*/results.json")):
        out.setdefault(f.parent.parent.name, []).append(json.loads(f.read_text("utf-8")))
    return out


def e3(root: Path) -> None:
    runs = load(root, "E3_deadline_spike")
    print("\n### E3 deadline spike (SUBMIT response time, ms; mean ± 95% CI over seeds)\n")
    print("| Config | Seeds | p50 | p95 | p99 | Jain | Failed |")
    print("|---|---|---|---|---|---|---|")
    for cfg, rs in runs.items():
        cols = [ci([r["submit_ms"][k] for r in rs]) for k in ("p50", "p95", "p99")]
        jain = ci([r["jain_index"] for r in rs])
        failed = sum(r["failed"] for r in rs)
        print(f"| {cfg} | {len(rs)} | {cols[0]} | {cols[1]} | {cols[2]} | {jain} | {failed} |")


def e5(root: Path) -> None:
    runs = load(root, "E5_failures")
    print("\n### E5 failures and recovery\n")
    print("| Label | Seed | Clients | Dropped | Lost | Duplicated | Rec p50 s | Rec p95 s | Pass |")
    print("|---|---|---|---|---|---|---|---|---|")
    for label, rs in runs.items():
        for r in rs:
            rec = r.get("recovery_s", {})
            print(
                f"| {label} | {r['seed']} | {r['n_clients']} | {r['dropped_clients']} | "
                f"{r['lost_answers']} | {r['duplicated_answers']} | {rec.get('p50', 0):.2f} | "
                f"{rec.get('p95', 0):.2f} | {r['pass']} |"
            )


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--root", default="results")
    a = p.parse_args()
    e3(Path(a.root))
    e5(Path(a.root))


if __name__ == "__main__":
    main()
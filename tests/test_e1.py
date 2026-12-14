"""Smoke test for Task C7: E1 runner (experiments/e1_concurrency.py)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_e1_quick_run_produces_summaries_and_table(tmp_path):
    cfg = tmp_path / "e1.yaml"
    cfg.write_text(
        "experiment: E1_concurrency\narrival_s: 1\nclient:\n  exam_s: 1.5\n  autosave_s: 0.5\n"
        "  heartbeat_s: 0.5\n  disconnect_prob: 0.2\n  request_timeout_s: 5\n",
        encoding="utf-8",
    )
    res = tmp_path / "results"
    r = subprocess.run(
        [sys.executable, str(ROOT / "experiments" / "e1_concurrency.py"), "--config", str(cfg),
         "--servers", "v1", "v3", "--sizes", "10", "20", "--seeds", "1", "2",
         "--workers", "1", "--source-ips", "0", "--results", str(res)],
        cwd=ROOT, capture_output=True, text=True, timeout=240,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    for server in ("v1_threaded", "v3_async"):
        for n in (10, 20):
            s = json.loads((res / f"{server}_n{n}" / "1" / "summary.json").read_text())
            assert s["ok"] == n and s["failed"] == 0
    md = (res / "_processed" / "aggregate.md").read_text()
    assert "v1_threaded_n10" in md and "v3_async_n20" in md

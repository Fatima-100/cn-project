"""Smoke test for Task B8: the E3 spike runs end to end and produces its outputs."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "experiments"))

import e3_deadline_spike as e3  # noqa: E402


def test_jain_index_bounds() -> None:
    assert e3.jain_index([5, 5, 5, 5]) == 1.0
    assert 0.25 <= e3.jain_index([1, 1, 1, 100]) < 0.5


def test_spike_inproc_completes_every_client(tmp_path) -> None:
    cfg = {
        "experiment": "E3_deadline_spike", "n_clients": 40, "arrival_s": 0.5, "spike_s": 0.5,
        "saves_per_client": 2, "nodelay": True,
        "flush_mode": {"policy": "group", "window_ms": 5, "max_batch": 50},
    }
    summary = e3.run_one(cfg, seed=1, host="", port=0, inproc=True, out_root=tmp_path)
    assert summary["completed"] == 40 and summary["failed"] == 0
    out = tmp_path / "E3_deadline_spike" / "nodelay_on_group" / "1"
    data = json.loads((out / "results.json").read_text(encoding="utf-8"))
    assert data["completed"] == 40 and 0 < data["jain_index"] <= 1.0
    assert (out / "latencies.csv").exists() and (out / "env.txt").exists()
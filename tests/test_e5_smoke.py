"""Smoke test for Task B9: a crash plus 5% disconnects loses and duplicates nothing."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "experiments"))

import e5_failures as e5  # noqa: E402


def test_crash_and_disconnects_lose_nothing(tmp_path) -> None:
    cfg = {
        "experiment": "E5_failures", "label": "v1_threaded",
        "server_cmd": "{python} server_threaded.py --host 127.0.0.1 --port {port} --db {db}",
        "n_clients": 20, "answers_per_client": 8, "think_s": [0.05, 0.15],
        "disconnect_fraction": 0.1, "crash_at_s": 0.5, "outage_s": 0.5,
        "backoff_base_s": 0.05, "backoff_cap_s": 0.5,
    }
    summary = e5.run_one(cfg, seed=1, out_root=tmp_path)
    assert summary["lost_answers"] == 0 and summary["duplicated_answers"] == 0
    assert summary["completed"] == 20 and summary["pass"]
    assert summary["server_crashed"] and summary["outage_s"] >= 0.5
    saved = tmp_path / "E5_failures" / "v1_threaded" / "1" / "results.json"
    assert json.loads(saved.read_text(encoding="utf-8"))["pass"] is True
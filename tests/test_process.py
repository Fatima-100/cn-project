"""Tests for Task C6: results pipeline (experiments/process.py)."""

from __future__ import annotations

import json

import pytest

from experiments.process import aggregate, flatten, main, mean_ci95, t_critical


def test_t_critical_for_five_seeds():
    assert t_critical(4) == pytest.approx(2.776)
    assert t_critical(100) == pytest.approx(1.96)


def test_mean_ci95_known_values():
    s = mean_ci95([10, 12, 14, 16, 18])
    assert s["mean"] == pytest.approx(14.0)
    # std = 3.1623, half = 2.776 * 3.1623 / sqrt(5) = 3.926
    assert s["ci95_high"] - s["mean"] == pytest.approx(3.926, abs=0.01)
    one = mean_ci95([5.0])
    assert one["ci95_low"] == one["ci95_high"] == 5.0
    assert mean_ci95([])["n"] == 0


def test_flatten_keeps_numbers_only():
    flat = flatten({"a": 1, "b": {"c": 2.5, "d": "x"}, "e": True, "f": [1]})
    assert flat == {"a": 1.0, "b.c": 2.5, "e": 1.0}


def test_aggregate_and_cli(tmp_path):
    for cfg, base in (("v1", 100.0), ("v3", 50.0)):
        for seed in range(1, 6):
            d = tmp_path / "E1" / cfg / str(seed)
            d.mkdir(parents=True)
            (d / "summary.json").write_text(
                json.dumps({"ok": 100, "submit_ms": {"p95": base + seed}, "jain_submit": 0.9})
            )
    agg = aggregate(tmp_path / "E1")
    assert agg["v1"]["submit_ms.p95"]["mean"] == pytest.approx(103.0)
    assert agg["v3"]["submit_ms.p95"]["n"] == 5
    main([str(tmp_path / "E1"), "--metrics", "submit_ms.p95", "jain_submit"])
    md = (tmp_path / "E1" / "_processed" / "aggregate.md").read_text()
    assert "v1" in md and "v3" in md and "submit_ms.p95" in md
    assert (tmp_path / "E1" / "_processed" / "aggregate.csv").exists()

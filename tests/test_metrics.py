"""Tests for Task C5: metrics.py."""

from __future__ import annotations

import csv
import json
import threading

from metrics import Metrics, percentile


def test_in_memory_contract_without_output_dir():
    m = Metrics()
    m.inc("a")
    m.inc("a", 4)
    m.gauge("g", 7)
    for v in range(1, 101):
        m.observe("lat", float(v))
    s = m.summary()
    assert s["counters"]["a"] == 5
    assert s["gauges"]["g"] == 7
    assert s["histograms"]["lat"]["count"] == 100
    assert s["histograms"]["lat"]["p50"] in (50.0, 51.0)
    assert s["histograms"]["lat"]["max"] == 100.0


def test_percentile_edges():
    assert percentile([], 99) == 0.0
    assert percentile([3.0], 99) == 3.0
    assert percentile([1.0, 2.0, 3.0, 4.0], 100) == 4.0


def test_thread_safe_counter():
    m = Metrics()

    def work():
        for _ in range(5000):
            m.inc("n")

    threads = [threading.Thread(target=work) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert m.counter("n") == 40_000


def test_csv_and_jsonl_written(tmp_path):
    m = Metrics(out_dir=tmp_path, prefix="t", interval_s=0.05)
    m.inc("req", 3)
    m.gauge("conns", 12)
    m.observe("lat_ms", 5.0)
    m.event("crash", why="test")
    m.stop()
    rows = list(csv.DictReader((tmp_path / "t.csv").open()))
    assert rows, "expected at least one CSV row"
    assert {"t_s", "req", "conns", "lat_ms_p95"} <= set(rows[-1])
    assert rows[-1]["req"] == "3"
    lines = [json.loads(x) for x in (tmp_path / "t.jsonl").read_text().splitlines()]
    kinds = [x["kind"] for x in lines]
    assert "event" in kinds and kinds[-1] == "summary"
    assert lines[-1]["counters"]["req"] == 3


def test_csv_header_grows_when_new_metric_appears(tmp_path):
    m = Metrics(out_dir=tmp_path, prefix="g", interval_s=0.05)
    m.inc("first")
    m._tick()
    m.inc("second")
    m.stop()
    rows = list(csv.DictReader((tmp_path / "g.csv").open()))
    assert "second" in rows[-1] and rows[0]["second"] == "0"

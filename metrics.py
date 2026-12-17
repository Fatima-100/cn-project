"""Observability metrics: counters, gauges, latency histograms, 1 Hz CSV and JSONL logs.

Owner: Member C (Task C5).

Shared contract (Task Book section 3):
- inc(name, delta=1)
- observe(name, value)
- gauge(name, value)

Output (only when an output directory is given, either ``out_dir=`` or the
``METRICS_DIR`` environment variable):
- ``<out_dir>/<prefix>.csv``    one row per second (1 Hz) with every counter, gauge and
                                per-interval histogram summary (count, p50, p95, p99, max).
- ``<out_dir>/<prefix>.jsonl``  one JSON object per line: events (``event()``) and a final
                                ``summary`` record with cumulative histogram percentiles.

Without an output directory the collector only keeps values in memory, so
``Metrics()`` is always safe to construct (server_async.py does exactly that).
"""

from __future__ import annotations

import csv
import json
import os
import random
import threading
import time
from pathlib import Path
from typing import Any

_RESERVOIR = 100_000  # max samples kept per histogram for cumulative percentiles


def percentile(sorted_values: list[float], pct: float) -> float:
    """Nearest-rank style percentile of an already sorted list (0 for an empty list)."""
    if not sorted_values:
        return 0.0
    idx = min(len(sorted_values) - 1, max(0, round(pct / 100 * (len(sorted_values) - 1))))
    return sorted_values[idx]


class Metrics:
    """Thread-safe metrics collector emitting a 1 Hz CSV and a JSONL event log."""

    def __init__(
        self,
        out_dir: str | os.PathLike[str] | None = None,
        prefix: str = "metrics",
        interval_s: float = 1.0,
    ) -> None:
        out = out_dir if out_dir is not None else os.environ.get("METRICS_DIR")
        self.out_dir: Path | None = Path(out) if out else None
        self.prefix = prefix
        self.interval_s = interval_s
        self._lock = threading.Lock()
        self._counters: dict[str, int] = {}
        self._gauges: dict[str, float] = {}
        self._interval_hist: dict[str, list[float]] = {}
        self._total_hist: dict[str, list[float]] = {}
        self._total_n: dict[str, int] = {}
        self._rows: list[dict[str, Any]] = []
        self._columns: list[str] = ["t_s", "ts"]
        self._t0 = time.monotonic()
        self._gauge_times: dict[str, float] = {}
        self._gauge_areas: dict[str, float] = {}
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._jsonl = None
        if self.out_dir is not None:
            self.out_dir.mkdir(parents=True, exist_ok=True)
            self._jsonl = open(  # noqa: SIM115 - closed in stop()
                self.out_dir / f"{self.prefix}.jsonl", "a", encoding="utf-8"
            )
            self.start()

    # ---- shared contract -------------------------------------------------------------
    def inc(self, name: str, delta: int = 1) -> None:
        with self._lock:
            self._counters[name] = self._counters.get(name, 0) + delta

    def observe(self, name: str, value: float) -> None:
        with self._lock:
            if self._thread is not None:
                self._interval_hist.setdefault(name, []).append(value)
            samples = self._total_hist.setdefault(name, [])
            n = self._total_n.get(name, 0) + 1
            self._total_n[name] = n
            if len(samples) < _RESERVOIR:
                samples.append(value)
            else:  # reservoir sampling keeps an unbiased sample of the whole run
                j = random.randrange(n)
                if j < _RESERVOIR:
                    samples[j] = value

    def gauge(self, name: str, value: float) -> None:
        with self._lock:
            now = time.monotonic()
            previous = self._gauge_times.get(name, self._t0)
            self._gauge_areas[name] = self._gauge_areas.get(name, 0.0) + (
                now - previous
            ) * self._gauges.get(name, 0.0)
            self._gauge_times[name] = now
            self._gauges[name] = value

    # ---- extras ----------------------------------------------------------------------
    def event(self, name: str, **fields: Any) -> None:
        """Append one structured event to the JSONL log."""
        self._write_json({"kind": "event", "event": name, **fields})

    def counter(self, name: str) -> int:
        with self._lock:
            return self._counters.get(name, 0)

    def summary(self) -> dict[str, Any]:
        """Cumulative counters, gauges and histogram percentiles (for the whole run)."""
        with self._lock:
            now = time.monotonic()
            window = max(now - self._t0, 1e-9)
            integrals = {}
            for name, value in self._gauges.items():
                area = self._gauge_areas[name] + (now - self._gauge_times[name]) * value
                integrals[name] = {"area": area, "window_s": window, "mean": area / window}
            hist = {}
            for name, samples in self._total_hist.items():
                s = sorted(samples)
                hist[name] = {
                    "count": self._total_n[name],
                    "mean": sum(s) / len(s) if s else 0.0,
                    "p50": percentile(s, 50),
                    "p95": percentile(s, 95),
                    "p99": percentile(s, 99),
                    "max": s[-1] if s else 0.0,
                }
            return {
                "counters": dict(self._counters),
                "gauges": dict(self._gauges),
                "histograms": hist,
                "gauge_integrals": integrals,
            }

    # ---- 1 Hz sampler ----------------------------------------------------------------
    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="metrics-1hz", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Flush the last row, write the summary record and close the files."""
        if self._thread is not None:
            self._stop.set()
            self._thread.join(timeout=self.interval_s * 3)
            self._thread = None
        if self.out_dir is not None:
            self._tick()
            self._write_json({"kind": "summary", **self.summary()})
            if self._jsonl is not None:
                self._jsonl.close()
                self._jsonl = None

    def _run(self) -> None:
        while not self._stop.wait(self.interval_s):
            self._tick()

    def _tick(self) -> None:
        with self._lock:
            row: dict[str, Any] = {
                "t_s": round(time.monotonic() - self._t0, 3),
                "ts": round(time.time(), 3),
            }
            row.update(self._counters)
            row.update(self._gauges)
            for name, vals in self._interval_hist.items():
                s = sorted(vals)
                row[f"{name}_n"] = len(s)
                row[f"{name}_p50"] = round(percentile(s, 50), 3)
                row[f"{name}_p95"] = round(percentile(s, 95), 3)
                row[f"{name}_p99"] = round(percentile(s, 99), 3)
                row[f"{name}_max"] = round(s[-1], 3) if s else 0.0
            self._interval_hist = {k: [] for k in self._interval_hist}
        self._rows.append(row)
        self._write_csv(row)

    def _write_csv(self, row: dict[str, Any]) -> None:
        if self.out_dir is None:
            return
        path = self.out_dir / f"{self.prefix}.csv"
        new_cols = [c for c in row if c not in self._columns]
        if new_cols or not path.exists():
            self._columns.extend(new_cols)  # header grew: rewrite the file once
            with path.open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=self._columns, restval=0)
                w.writeheader()
                w.writerows(self._rows)
        else:
            with path.open("a", newline="", encoding="utf-8") as f:
                csv.DictWriter(f, fieldnames=self._columns, restval=0).writerow(row)

    def _write_json(self, obj: dict[str, Any]) -> None:
        if self._jsonl is None:
            return
        obj.setdefault("ts", round(time.time(), 3))
        with self._lock:
            self._jsonl.write(json.dumps(obj) + "\n")
            self._jsonl.flush()

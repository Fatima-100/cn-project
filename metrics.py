"""Observability metrics: counters, gauges, latency histograms, 1 Hz CSV and JSONL logs.

Owner: Member C (Task C5).
Shared contract (Task Book §3):
- inc(name, delta=1)
- observe(name, value)
- gauge(name, value)
"""

from __future__ import annotations


class Metrics:
    """Thread/async-safe metrics collector emitting 1 Hz CSV and JSONL event logs."""

    def inc(self, name: str, delta: int = 1) -> None:
        raise NotImplementedError("Implemented by Member C (Task C5)")

    def observe(self, name: str, value: float) -> None:
        raise NotImplementedError("Implemented by Member C (Task C5)")

    def gauge(self, name: str, value: float) -> None:
        raise NotImplementedError("Implemented by Member C (Task C5)")

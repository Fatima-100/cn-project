"""Task B7: fsync micro-benchmark (gives the disk service time for the analytical model).

Usage:  python data/bench_fsync.py [N]
Measures (1) raw write+fsync per call and (2) SQLite WAL synchronous=FULL commit per
transaction, then group commit of 100 rows per transaction. Virtual disks (Docker/WSL2)
may hide the true fsync cost -- say so in the report's limitations.
"""

from __future__ import annotations

import os
import sqlite3
import statistics
import sys
import tempfile
import time
from pathlib import Path


def _summary(name: str, samples_ms: list[float], rows_per_op: int = 1) -> None:
    samples_ms.sort()
    p95 = samples_ms[int(0.95 * (len(samples_ms) - 1))]
    mean = statistics.mean(samples_ms)
    print(
        f"{name:<34} mean={mean:8.3f} ms  p95={p95:8.3f} ms  "
        f"max={samples_ms[-1]:8.3f} ms  rows/s~{rows_per_op * 1000 / mean:9.0f}"
    )


def bench_raw_fsync(directory: Path, n: int) -> None:
    path = directory / "raw.bin"
    samples: list[float] = []
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | getattr(os, "O_BINARY", 0))
    try:
        for _ in range(n):
            t0 = time.perf_counter()
            os.write(fd, b"x" * 200)
            os.fsync(fd)
            samples.append((time.perf_counter() - t0) * 1000)
    finally:
        os.close(fd)
    _summary("raw write+fsync (200 B)", samples)


def bench_sqlite(directory: Path, n: int, batch: int) -> None:
    db = sqlite3.connect(directory / f"b{batch}.db", isolation_level=None)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=FULL")
    db.execute("CREATE TABLE a (id INTEGER PRIMARY KEY, v TEXT)")
    samples: list[float] = []
    for _ in range(max(1, n // batch)):
        t0 = time.perf_counter()
        db.execute("BEGIN")
        for _ in range(batch):
            db.execute("INSERT INTO a (v) VALUES (?)", ("x" * 100,))
        db.execute("COMMIT")
        samples.append((time.perf_counter() - t0) * 1000)
    db.close()
    _summary(f"sqlite WAL FULL, {batch} row(s)/commit", samples, rows_per_op=batch)


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 500
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        print(f"fsync benchmark, n={n}, dir={d}")
        bench_raw_fsync(d, n)
        bench_sqlite(d, n, 1)
        bench_sqlite(d, n, 100)


if __name__ == "__main__":
    main()
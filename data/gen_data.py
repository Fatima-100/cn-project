"""Task B7: test data and fsync micro-benchmark.

    python data/gen_data.py                 # writes data/paper.txt and data/students.csv
    python data/gen_data.py --bench         # also runs the fsync benchmark -> data/fsync_bench.json

paper.txt      about 200 KB question paper (deterministic for a given --seed)
students.csv   student_id,credential for 2,000 students (S0001 .. S2000)
make_answers() answer generator reused by tests and experiments
The benchmark measures the disk cost that sets the SERVICE TIME of a commit in the model.
Virtual disks (Docker, WSL2, VMs) may hide the real fsync cost: say so in the limitations.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import random
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent
PAPER_BYTES = 200 * 1024
N_STUDENTS = 2000
N_QUESTIONS = 40
CHOICES = "ABCD"


def make_paper(seed: int = 1, size: int = PAPER_BYTES) -> bytes:
    """Return a deterministic question paper of about ``size`` bytes."""
    rng = random.Random(seed)
    lines = ["ONLINE EXAM - COMPUTER NETWORKS", ""]
    q = 1
    while sum(len(x) + 1 for x in lines) < size:
        words = " ".join(rng.choice(_WORDS) for _ in range(rng.randint(40, 90)))
        lines.append(f"Q{q}. {words}?")
        lines.extend(f"   ({c}) {' '.join(rng.choice(_WORDS) for _ in range(8))}" for c in CHOICES)
        lines.append("")
        q += 1
    return "\n".join(lines).encode("utf-8")[:size]


def make_students(n: int = N_STUDENTS) -> list[tuple[str, str]]:
    return [(f"S{i:04d}", f"pw{i:04d}") for i in range(1, n + 1)]


def make_answers(student_id: str, n_questions: int = N_QUESTIONS, seed: int = 1) -> list[tuple]:
    """Deterministic answers for one student: [(seq, qid, answer), ...] with seq = 1..n."""
    rng = random.Random(f"{seed}:{student_id}")
    return [(i, f"Q{i}", rng.choice(CHOICES)) for i in range(1, n_questions + 1)]


def bench_fsync(n: int = 200) -> dict:
    """Time write+fsync of 4 KB, and SQLite WAL commits (synchronous=FULL) per batch size."""
    out: dict = {
        "platform": platform.platform(), "python": platform.python_version(),
        "cpus": os.cpu_count(), "n": n,
    }
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        times = []
        with open(Path(tmp) / "f.bin", "wb") as f:
            for _ in range(n):
                t = time.perf_counter()
                f.write(os.urandom(4096))
                f.flush()
                os.fsync(f.fileno())
                times.append((time.perf_counter() - t) * 1000)
        out["raw_fsync_ms"] = _summ(times)

        db = sqlite3.connect(str(Path(tmp) / "b.db"), isolation_level=None)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("CREATE TABLE a (s TEXT, q TEXT, seq INT, ans TEXT)")
        out["sqlite_commit"] = {}
        for batch in (1, 10, 100):
            per_commit = []
            for _ in range(max(10, n // batch)):
                t = time.perf_counter()
                db.execute("BEGIN")
                for i in range(batch):
                    db.execute("INSERT INTO a VALUES ('s','q',?,?)", (i, "A"))
                db.execute("COMMIT")
                per_commit.append((time.perf_counter() - t) * 1000)
            s = _summ(per_commit)
            s["ms_per_answer"] = round(s["mean_ms"] / batch, 4)
            out["sqlite_commit"][f"batch_{batch}"] = s
        db.close()
    return out


def _summ(v: list[float]) -> dict:
    v = sorted(v)
    return {
        "mean_ms": round(statistics.fmean(v), 4),
        "p50_ms": round(v[len(v) // 2], 4),
        "p95_ms": round(v[min(len(v) - 1, int(len(v) * 0.95))], 4),
        "max_ms": round(v[-1], 4),
        "fsyncs_per_s": round(1000 / statistics.fmean(v), 1),
    }


def main() -> None:
    p = argparse.ArgumentParser(description="B7 test data and fsync benchmark")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--bench", action="store_true")
    p.add_argument("--out", default=str(DATA_DIR))
    a = p.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "paper.txt").write_bytes(make_paper(a.seed))
    with open(out / "students.csv", "w", encoding="utf-8", newline="") as f:
        f.write("student_id,credential\n")
        f.writelines(f"{s},{c}\n" for s, c in make_students())
    print(f"wrote {out / 'paper.txt'} and {out / 'students.csv'}")
    if a.bench:
        result = bench_fsync()
        (out / "fsync_bench.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result, indent=2))


_WORDS = (
    "packet segment window congestion handshake retransmit timeout socket buffer router "
    "latency throughput backlog queue checksum sequence acknowledgement datagram flow "
    "header payload bandwidth delay loss protocol connection server client session "
    "durable commit frame stream address port kernel ephemeral keepalive heartbeat"
).split()

if __name__ == "__main__":
    main()
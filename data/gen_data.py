"""Task B7: generate test data (question paper, student list) and an answer generator.

Usage:  python data/gen_data.py
Writes data/paper.txt (~200 KB) and data/students.csv (2,000 students). Deterministic.
"""

from __future__ import annotations

import csv
import random
from pathlib import Path

DATA_DIR = Path(__file__).parent
N_STUDENTS = 2000
N_QUESTIONS = 100
TARGET_PAPER_BYTES = 200 * 1024
CHOICES = ("A", "B", "C", "D")


def make_paper(seed: int = 7) -> bytes:
    rng = random.Random(seed)
    words = "network transport segment window congestion socket queue packet latency".split()
    lines: list[str] = []
    for q in range(1, N_QUESTIONS + 1):
        text = " ".join(rng.choice(words) for _ in range(180))
        lines.append(f"Q{q}. {text}\n  (A) option a  (B) option b  (C) option c  (D) option d\n")
    body = "\n".join(lines).encode("utf-8")
    if len(body) < TARGET_PAPER_BYTES:
        body += b"\n" + b"-" * (TARGET_PAPER_BYTES - len(body) - 1)
    return body[:TARGET_PAPER_BYTES]


def make_students(n: int = N_STUDENTS) -> list[tuple[str, str]]:
    return [(f"S{i:04d}", f"pw{i:04d}") for i in range(1, n + 1)]


def answers_for(student_id: str, seed: int = 0, n_questions: int = N_QUESTIONS) -> dict[str, str]:
    """Deterministic answers {qid: choice} for one student."""
    rng = random.Random(f"{seed}:{student_id}")
    return {f"Q{q}": rng.choice(CHOICES) for q in range(1, n_questions + 1)}


def main() -> None:
    (DATA_DIR / "paper.txt").write_bytes(make_paper())
    with (DATA_DIR / "students.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["student_id", "credential"])
        writer.writerows(make_students())
    print("wrote data/paper.txt and data/students.csv")


if __name__ == "__main__":
    main()
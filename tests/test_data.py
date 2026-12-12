"""Tests for Task B7: data generator."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "data"))

import gen_data  # noqa: E402


def test_paper_size_and_determinism() -> None:
    assert len(gen_data.make_paper()) == 200 * 1024
    assert gen_data.make_paper() == gen_data.make_paper()


def test_students_and_answers() -> None:
    students = gen_data.make_students()
    assert len(students) == 2000 and len({s for s, _ in students}) == 2000
    a = gen_data.answers_for("S0001", seed=1)
    assert a == gen_data.answers_for("S0001", seed=1)
    assert len(a) == 100 and set(a.values()) <= set(gen_data.CHOICES)
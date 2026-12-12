"""Task B7: the generated test data is the right size and deterministic."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "data"))

import gen_data  # noqa: E402


def test_paper_size_and_determinism() -> None:
    p = gen_data.make_paper(1)
    assert 190 * 1024 <= len(p) <= 210 * 1024
    assert p == gen_data.make_paper(1) and p != gen_data.make_paper(2)


def test_students_and_answers() -> None:
    s = gen_data.make_students()
    assert len(s) == 2000 and len({x[0] for x in s}) == 2000
    a = gen_data.make_answers("S0001")
    assert a == gen_data.make_answers("S0001") and [x[0] for x in a] == list(range(1, 41))


def test_bench_runs() -> None:
    r = gen_data.bench_fsync(n=20)
    assert r["raw_fsync_ms"]["mean_ms"] > 0 and "batch_100" in r["sqlite_commit"]
"""Tests for Task B4: durable answer store (store.py).

Contract these tests pin down:
- AnswerStore(db_path) with close()
- save(session, qid, seq, answer) -> Future that completes only after the durable commit
- for each (session, qid) the highest seq wins; equal or lower seq changes nothing
- held(session) -> list of (qid, seq); get_answer(session, qid) -> str | None
- mark_submitted(session, seq) -> Future; is_submitted(session) -> bool
- set_flush_mode('per_save' | 'group', window_ms, max_batch)
"""

import subprocess
import sys
import threading
from pathlib import Path

import pytest

from store import AnswerStore

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(params=["per_save", "group"])
def store(request, tmp_path):
    s = AnswerStore(str(tmp_path / "exam.db"))
    s.set_flush_mode(request.param, window_ms=5, max_batch=50)
    yield s
    s.close()


def test_save_then_held_and_get_answer(store) -> None:
    store.save("s1", "Q1", 1, "A").result(timeout=5)
    store.save("s1", "Q2", 2, "B").result(timeout=5)
    assert sorted(store.held("s1")) == [("Q1", 1), ("Q2", 2)]
    assert store.get_answer("s1", "Q2") == "B"
    assert store.get_answer("s1", "Q9") is None
    assert store.held("other") == []


def test_higher_seq_wins_lower_or_equal_ignored(store) -> None:
    store.save("s1", "Q1", 5, "first").result(timeout=5)
    store.save("s1", "Q1", 3, "stale").result(timeout=5)
    assert store.get_answer("s1", "Q1") == "first"
    store.save("s1", "Q1", 5, "duplicate").result(timeout=5)
    assert store.get_answer("s1", "Q1") == "first"
    store.save("s1", "Q1", 9, "newest").result(timeout=5)
    assert store.get_answer("s1", "Q1") == "newest"
    assert store.held("s1") == [("Q1", 9)]


def test_future_is_a_real_future_and_duplicates_complete(store) -> None:
    f1 = store.save("s1", "Q1", 1, "A")
    f2 = store.save("s1", "Q1", 1, "A")
    f1.result(timeout=5)
    f2.result(timeout=5)
    assert store.held("s1") == [("Q1", 1)]


def test_submit_is_durable_and_idempotent(store) -> None:
    assert not store.is_submitted("s1")
    store.mark_submitted("s1", 10).result(timeout=5)
    store.mark_submitted("s1", 10).result(timeout=5)
    assert store.is_submitted("s1")
    assert not store.is_submitted("s2")


def test_data_survives_reopen(tmp_path) -> None:
    path = str(tmp_path / "exam.db")
    s = AnswerStore(path)
    s.save("s1", "Q1", 1, "A").result(timeout=5)
    s.mark_submitted("s1", 2).result(timeout=5)
    s.close()
    s2 = AnswerStore(path)
    assert s2.held("s1") == [("Q1", 1)]
    assert s2.get_answer("s1", "Q1") == "A"
    assert s2.is_submitted("s1")
    s2.close()


def test_many_concurrent_saves_all_complete(store) -> None:
    futures = []
    lock = threading.Lock()

    def worker(i: int) -> None:
        for q in range(5):
            f = store.save(f"s{i}", f"Q{q}", q + 1, f"ans{i}-{q}")
            with lock:
                futures.append(f)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(40)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    for f in futures:
        f.result(timeout=10)
    assert len(futures) == 200
    for i in range(40):
        assert len(store.held(f"s{i}")) == 5


def test_set_flush_mode_rejects_unknown_mode(store) -> None:
    with pytest.raises(ValueError):
        store.set_flush_mode("sometimes")


_CHILD = """
import sys
from store import AnswerStore
s = AnswerStore(sys.argv[1])
s.set_flush_mode(sys.argv[2], window_ms=5, max_batch=50)
i = 0
while True:
    i += 1
    s.save("sess", f"Q{i}", i, "x" * 50).result()
    print(i, flush=True)
"""


@pytest.mark.parametrize("mode", ["per_save", "group"])
def test_hard_kill_loses_no_acknowledged_answer(tmp_path, mode) -> None:
    """The B4 'done when': kill -9 mid-load must lose zero ACKed answers."""
    db = str(tmp_path / "kill.db")
    proc = subprocess.Popen(
        [sys.executable, "-u", "-c", _CHILD, db, mode],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        text=True,
    )
    acked: list[int] = []
    assert proc.stdout is not None
    for line in proc.stdout:
        acked.append(int(line))
        if len(acked) >= 60:
            break
    proc.kill()  # hard kill: no cleanup, no flush
    proc.wait(timeout=10)
    assert acked, "child never acknowledged anything"

    s = AnswerStore(db)
    held = {q: seq for q, seq in s.held("sess")}
    s.close()
    missing = [i for i in acked if held.get(f"Q{i}") != i]
    assert not missing, f"acknowledged answers lost after kill: {missing[:5]}"
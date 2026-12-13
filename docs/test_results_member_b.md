
# Test and Experiment Results — Member B

*Results for tasks B2–B9. Collected for report sections §3 and §4 (Task B10).*

## Environment

| Item | Value |
|---|---|
| Date | [12/13/2026] |
| Machine | Windows 11 (10.0.26200), 8 CPUs |
| Python | 3.14.7 |
| pytest | 9.2.0 (plugin: pytest-asyncio 1.5.0, mode AUTO) |
| Git commit | [5882667] |
| Servers tested | V1 (thread-per-connection), V3 (asyncio) |
| Load mode | loopback, single machine, no network emulation |

---

## T1. Whole test suite and lint

- **Task / requirement:** all modules (B2–B9), CI gate
- **Command:** `pytest -v` and `ruff check .`
- **Expected result:** all tests pass, no lint errors
- **Actual result:** `393 passed in 36.04s`; `All checks passed!`
- **Status:** PASS
- **Evidence file:** results/member_b/T1_pytest_all.txt, T1_ruff.txt
- **Notes:** pytest prints a `PytestDeprecationWarning` that `asyncio_default_fixture_loop_scope` is unset. It is only a warning and does not affect results.

Tests per file (from the T1 run):

| File | Tests | Result |
|---|---|---|
| tests/test_protocol.py | 313 | passed |
| tests/test_correctness.py | 34 (17 tests × 2 servers) | passed |
| tests/test_store.py | 15 | passed |
| tests/test_sessions.py | 10 | passed |
| tests/test_limits.py | 6 | passed |
| tests/test_experiments_a.py | 4 | passed |
| tests/test_data.py | 3 | passed |
| tests/test_server_async.py | 3 | passed |
| tests/test_e3_smoke.py | 2 | passed |
| tests/test_stubs.py | 2 | passed |
| tests/test_e5_smoke.py | 1 | passed |
| **Total** | **393** | **all passed** |

---

## T2. Protocol framing (B2)

- **Task / requirement:** B2, F1/F2 (framing, partial reads and writes)
- **Command:** `pytest tests/test_protocol.py -v`
- **Expected result:** every framing test passes, including splits at every byte boundary, oversize frames, malformed frames and fuzz
- **Actual result:** `313 passed in 1.56s`
- **Status:** PASS
- **Evidence file:** results/member_b/T2_protocol.txt
- **What it proves:** a frame split at any byte position, or one byte at a time, decodes correctly; several frames in one read decode correctly; an oversize frame is rejected from the 4-byte header alone; zero-length, non-UTF-8, non-JSON and non-object bodies raise `ProtocolError`; random bytes only ever raise `ProtocolError`; the paper is split into chunks and rebuilt exactly.
- **Notes:** the count is high because one test is repeated at every byte-split position.

---

## T3. Sessions (B3)

- **Task / requirement:** B3, F3 (sessions, resume, timer)
- **Command:** `pytest tests/test_sessions.py -v`
- **Expected result:** all pass, including the restart test
- **Actual result:** `10 passed in 2.21s`
- **Status:** PASS
- **Evidence file:** results/member_b/T3_sessions.txt
- **Tests and what they prove:**

| Test | What it proves |
|---|---|
| test_create_returns_128_bit_hex_token_and_new_state | 128-bit token (32 hex characters), state NEW |
| test_tokens_are_unique_per_student | 200 students get 200 different tokens |
| test_relogin_returns_same_session_and_does_not_reset_timer | logging in again cannot reset the timer |
| test_lookup_known_and_unknown | lookup returns None for an unknown token |
| test_remaining_counts_down_and_never_increases | timer only goes down |
| test_remaining_hits_zero_after_deadline_and_unknown_raises | timer stops at zero; unknown token raises |
| test_resume_activates_and_returns_dict | RESUME moves NEW to ACTIVE |
| test_submitted_is_one_way_and_idempotent | SUBMITTED never goes back; repeat is harmless |
| test_concurrent_create_same_student_gives_one_session | 50 threads, one session |
| test_sessions_and_deadline_survive_restart | sessions and the absolute deadline survive a restart |

- **Notes:** on Windows, the sessions database is opened in WAL mode (`synchronous=FULL`), because the default journal made commits slow enough to fail the restart test.

---

## T4. Store: durability, group commit, idempotency (B4)

- **Task / requirement:** B4, F4/F5 (idempotency, durability and flush policy)
- **Command:** `pytest tests/test_store.py -v`
- **Expected result:** all pass in both flush modes (per_save and group)
- **Actual result:** `15 passed in 4.06s`
- **Status:** PASS
- **Evidence file:** results/member_b/T4_store.txt
- **What it proves:**
  - a saved answer is returned by `held()`;
  - the highest `seq` wins, and a lower or equal `seq` changes nothing;
  - the returned object is a real Future, and duplicates also complete;
  - SUBMIT is durable and idempotent;
  - data survives closing and reopening the database;
  - many concurrent saves all complete;
  - an unknown flush mode is rejected;
  - **`test_hard_kill_loses_no_acknowledged_answer` passes in both modes: a hard kill loses no acknowledged answer.**

---

## T5. End-to-end correctness on V1 and V3 (B6)

- **Task / requirement:** B6, F1–F5 on both servers
- **Command:** `pytest tests/test_correctness.py -v`
- **Expected result:** each of the 17 tests passes once for V1 and once for V3
- **Actual result:** `34 passed in 20.88s` (17 on `v1_threaded`, 17 on `v3_async`)
- **Status:** PASS
- **Evidence file:** results/member_b/T5_correctness.txt
- **Tests (each run on both servers):** full lifecycle; partial writes byte by byte; two frames in one write; slow reader still gets the whole paper; duplicate SAVE is idempotent; stale lower seq does not overwrite; duplicate SUBMIT returns the final ACK both times; lost-ACK retry after reconnect; RESUME returns everything ACKed; server restart loses no ACKed answer; timer never increases; re-login does not reset the timer; oversize frame gets BAD_FRAME and close; garbage body gets BAD_FRAME; requests without a valid session are UNAUTHORIZED; unknown message type is an error and not a crash; 40 concurrent clients, zero lost answers.
- **Notes:** V1 runs as a subprocess, V3 in-process. Both use the same `SessionManager` and `AnswerStore`.

---

## T6. fsync benchmark (B7)

- **Task / requirement:** B7, service time for the model (Member C, C11)
- **Command:** `python data/gen_data.py --bench`
- **Expected result:** the cost per answer falls as the commit batch grows
- **Actual result:**

| Measurement | Mean ms | p50 ms | p95 ms | Max ms | Commits/s | ms per answer |
|---|---|---|---|---|---|---|
| Raw write + fsync (4 KB) | 2.0819 | 1.793 | 3.8106 | 12.0264 | 480.3 | — |
| SQLite commit, batch 1 | 2.1187 | 1.8053 | 3.8938 | 6.4018 | 472.0 | 2.1187 |
| SQLite commit, batch 10 | 3.0140 | 2.7696 | 8.2863 | 8.2863 | 331.8 | 0.3014 |
| SQLite commit, batch 100 | 4.7638 | 4.1302 | 8.6299 | 8.6299 | 209.9 | 0.0476 |

- **Status:** PASS
- **Evidence file:** results/member_b/T6_fsync.txt, data/fsync_bench.json
- **Finding:** one commit costs about 2 ms whatever the batch size, so committing 100 answers together costs about 0.05 ms per answer. That is about 44 times less than committing each answer alone (2.12 ms). This is why group commit helps under a deadline spike.
- **Notes:** n = 200 writes on one Windows laptop disk. Virtual disks can hide the real fsync cost, so state this in the limitations. The command also regenerated `data/paper.txt` and `data/students.csv`.

---

## T7. E5 failures and recovery (B9)

- **Task / requirement:** B9, F3/F4/F5 under failure
- **Command:** `python experiments/e5_failures.py --n-clients 200 --seed [1..5]`
- **Scenario:** 200 clients; 5% (10) drop the connection right after a SAVE (lost ACK); the server is killed with a hard kill about 5 s in and restarted on the same database after a 3 s outage; clients reconnect with exponential backoff and jitter; at the end every client verifies its ACKed answers.
- **Expected result:** 0 lost answers, 0 duplicated answers, every client completes
- **Actual result (5 seeds):**

| Seed | Clients | Dropped | Lost | Duplicated | Recovery p50 (s) | Recovery p95 (s) | Pass |
|---|---|---|---|---|---|---|---|
| 1 | 200 | 10 | 0 | 0 | 4.17 | 4.46 | True |
| 2 | 200 | 10 | 0 | 0 | 3.89 | 4.17 | True |
| 3 | 200 | 10 | 0 | 0 | 3.83 | 4.12 | True |
| 4 | 200 | 10 | 0 | 0 | 3.98 | 4.31 | True |
| 5 | 200 | 10 | 0 | 0 | 4.20 | 4.45 | True |

- **Status:** PASS
- **Evidence file:** results/E5_failures/v1_threaded/[1..5]/results.json
- **Finding:** no acknowledged answer was lost and none was stored twice in any of 5 seeds. Recovery p50 is about 4 s, of which 3 s is the configured outage.
- **Notes:** server tested was V1 (threaded). 200 clients on loopback, not the 2,000-client lab run.

---

## Summary

| Test | Area | Result |
|---|---|---|
| T1 | Whole suite + lint | 393 passed, lint clean |
| T2 | Protocol framing | 313 passed |
| T3 | Sessions | 10 passed |
| T4 | Store | 15 passed |
| T5 | Correctness V1 + V3 | 34 passed |
| T6 | fsync benchmark | batch 100 is about 44× cheaper per answer than batch 1 |
| T7 | E5 failures, 5 seeds | 0 lost, 0 duplicated in all seeds |
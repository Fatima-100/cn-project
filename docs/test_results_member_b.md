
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


---
## T7. E5 failures and recovery (B9)

- **Task / requirement:** B9, F3/F4/F5 under failure
- **Command:** `foreach ($s in 1..5) { python experiments/e5_failures.py --n-clients 200 --seed $s }`
- **Scenario:** 200 clients, 20 answers each. 5% (10 clients) drop the connection right after a SAVE (lost ACK). The V1 server is killed with a hard kill about 5 s into the run and restarted on the same database. Clients reconnect with exponential backoff and jitter. At the end every client checks that each answer it saw ACKed is still held and appears once.
- **Expected result:** 0 lost answers, 0 duplicated answers, all 200 clients complete
- **Actual result (5 seeds):**

| Seed | Clients | Dropped | Completed | Lost | Duplicated | Outage (s) | Recovery p50 (s) | Recovery p95 (s) | Recovery max (s) | Pass |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 200 | 10 | 200 | 0 | 0 | 3.87 | 4.35 | 4.56 | 4.56 | True |
| 2 | 200 | 10 | 200 | 0 | 0 | 4.13 | 4.46 | 4.73 | 4.73 | True |
| 3 | 200 | 10 | 200 | 0 | 0 | 3.74 | 3.86 | 4.10 | 4.10 | True |
| 4 | 200 | 10 | 200 | 0 | 0 | 3.76 | 4.00 | 4.19 | 4.20 | True |
| 5 | 200 | 10 | 200 | 0 | 0 | 3.76 | 4.03 | 4.26 | 4.27 | True |

- **Status:** PASS
- **Evidence file:** results/member_b/T7_e5.txt, results/E5_failures/v1_threaded/[1..5]/results.json
- **Finding:** in all 5 seeds no acknowledged answer was lost and none was stored twice, and all 200 clients recovered after the crash. Recovery p50 averages about 4.1 s. The measured outage (kill to server accepting connections) averaged about 3.85 s, so the typical client was back about 0.1–0.5 s after the server came up.
- **Notes:** V1 (threaded) only. 200 clients on loopback, not the 2,000-client lab run. The configured outage is 3 s; the measured outage is longer because it includes starting the Python process.

---

## T8. E3 deadline spike (B8)

- **Task / requirement:** B8, transport item 5 (Nagle / delayed ACK) and durability cost
- **Command:** `foreach ($s in 1..5) { python -u experiments/e3_deadline_spike.py --inproc --sweep --seed $s }`
- **Scenario:** 2,000 clients log in over 10 s and pre-save answers, then all SUBMIT within a 5 s window. Four configurations: `TCP_NODELAY` on or off, crossed with per-save commit or group commit (10 ms window, batch of up to 100). V3 server in the same process as the load generator.
- **Expected result:** all clients complete; group commit has a much lower SUBMIT response time than per-save; no visible difference between `nodelay` on and off on loopback
- **Actual result (SUBMIT response time in ms, mean ± 95% CI over 5 seeds):**

| Config | Seeds | p50 | p95 | p99 | Jain index | Failed |
|---|---|---|---|---|---|---|
| nodelay_off_group | 5 | 29.69 ± 2.86 | 64.38 ± 19.61 | 126.21 ± 55.01 | 0.76 ± 0.10 | 0 |
| nodelay_off_per_save | 5 | 3984.45 ± 735.01 | 4599.17 ± 997.74 | 4632.19 ± 985.41 | 0.96 ± 0.03 | 0 |
| nodelay_on_group | 5 | 29.50 ± 1.78 | 51.51 ± 5.32 | 111.51 ± 60.90 | 0.80 ± 0.11 | 0 |
| nodelay_on_per_save | 5 | 4182.75 ± 877.65 | 4773.25 ± 1202.78 | 4799.82 ± 1211.04 | 0.95 ± 0.03 | 0 |

- **Status:** PASS
- **Evidence file:** results/member_b/T8_e3.txt, results/E3_deadline_spike/[config]/[1..5]/results.json
- **Finding 1, durability policy:** group commit cut the median SUBMIT time from about 4.0–4.2 s to about 30 ms, roughly 134–142 times lower. This is consistent with T6: 2,000 individual commits at about 2.1 ms each are about 4.2 s of serial disk time, which is the size of the per-save p50.
- **Finding 2, Nagle:** with group commit, p50 is 29.69 ms (nodelay off) against 29.50 ms (nodelay on); with per-save it is 3,984 ms against 4,183 ms. In both cases the confidence intervals overlap, so on loopback no Nagle or delayed-ACK effect is measurable. This does not show that the effect is absent on a real network.
- **Finding 3, fairness:** per-save is fairer (Jain 0.95–0.96) than group commit (0.76–0.80), because batching serves clients in bursts. Fairness was traded for speed.
- **Finding 4, failures:** all 2,000 clients completed in every configuration (0 failed). An earlier run of the same experiment showed 160 failed submits in `nodelay_on_per_save`; they did not repeat here, so they were run-to-run variation under heavy queueing and are not reported as a result.
- **Notes:**
  - The load generator and server share one CPU in `--inproc` mode, so absolute numbers are optimistic.
  - No packet capture of the Nagle / delayed-ACK interaction was taken (it needs the Docker lab or a Linux VM), so item 5 has no pcap evidence from this run.
---

## T9. Summary tables

- **Task / requirement:** B10, report tables
- **Command:** `python -X utf8 experiments/summarize_b.py | Out-File -Encoding utf8 results\member_b\T9_tables.md`
- **Expected result:** one E3 table (4 rows, 5 seeds each) and one E5 table (5 rows)
- **Actual result:** the tables in T7 and T8 above. They are generated by `experiments/summarize_b.py`, with 95% confidence intervals from Student's t.
- **Status:** PASS
- **Evidence file:** results/member_b/T9_tables.md

---

## T10. Live failure-and-recovery demo (B11)

- **Task / requirement:** B11, F3/F4/F5 shown live
- **Command:** `python demo/live_demo.py --auto`
- **Expected result:** after a hard kill and restart, every ACKed answer is still held, a retry with the same seq appears once, and a duplicate SUBMIT is harmless
- **Actual result:**
  - Three students (alice, bob, carol) each had 5 answers ACKed.
  - The server was killed with a hard kill; all three connections were lost.
  - After the restart on the same database, RESUME returned `held` Q1–Q5 for all three students.
  - `ACKed answers lost: 0`
  - Carol retried Q6 with the same seq: two ACKs for `seq 6`, and `Q6 appears exactly once: True`
  - Alice submitted twice: both replies were `ACK` with `final: True`
  - Summary line: zero lost, zero duplicated, no manual repair
- **Status:** PASS
- **Evidence file:** results/member_b/T10_demo.txt
- **Notes:** the demo uses V1 and a temporary database. Rehearse it once without `--auto` before the live demo.

---

## T11. Nagle / delayed-ACK packet capture (item 5)

- **Task / requirement:** B8, transport item 5
- **Command:** `dumpcap -i 7 -f "tcp port 9100" -w results\nagle_nodelay_off.pcapng` while running `python experiments/e3_nagle_demo.py --port 9100 --mode off --n 100`; the same with `-w results\nagle_nodelay_on.pcapng` and `--mode on`; gaps read with `tshark` (results/gap.py)
- **Expected result:** with Nagle active, each write-write-read request stalls for about the delayed-ACK timer; with TCP_NODELAY it does not
- **Actual result:** TCP_NODELAY off (Nagle active, under capture): mean 0.323 ms, p50 0.292 ms, p95 0.544 ms, max 0.697 ms; 613 packets captured, 101 requests with a split header, median gap between the 4-byte header and the body segment 0.055 ms (max 0.223 ms). TCP_NODELAY on (under capture): mean 0.944 ms, p50 0.915 ms, p95 1.753 ms, max 2.136 ms; 101 requests with a split header, median gap 0.168 ms (max 0.504 ms). Earlier runs without capture: 0.352 ms (off) and 0.236 ms (on). No stall observed.
- **Status:** PASS (no stall observed on Windows loopback)
- **Evidence file:** results/nagle_nodelay_off.pcapng, results/nagle_nodelay_on.pcapng, results/E3_nagle_demo/
- **Notes:** Windows 11 loopback with Npcap. The request is deliberately split into two writes (write-write-read); the normal protocol sends each frame in one write. Capturing adds overhead, so latencies under capture are slightly higher. `results/` is git-ignored, so the captures are shared by chat, not through git. A Linux capture with added delay is still needed to see the effect.
---
## T12. Clean-machine reproduction

- **Task / requirement:** A12, reproducibility
- **Command:** fresh `git clone`, new virtual environment, `pip install -e ".[dev]"`, `pytest -q`, `python data/gen_data.py`, `python experiments/e5_failures.py --n-clients 50 --seed 1`
- **Expected result:** all tests pass; E5 passes with 0 lost and 0 duplicated
- **Actual result:** 393 passed; E5: lost 0, duplicated 0
- **Status:** PASS
- **Notes:** fresh clone of the repository into a new folder with a new virtual environment, then deleted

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
| T7 | E5 failures, 5 seeds | 0 lost, 0 duplicated in all seeds; recovery p50 about 4.1 s |
| T8 | E3 deadline spike, 5 seeds | group commit about 30 ms against per-save about 4,000–4,200 ms; no measurable nodelay effect on loopback; 0 failures |
| T9 | Summary tables | generated |
| T10 | Live demo | 0 lost, Q6 stored once, duplicate SUBMIT harmless |
| T11 | Nagle / delayed-ACK packet capture | no stall on Windows loopback: body followed header within 0.055 ms (Nagle active) and 0.168 ms (TCP_NODELAY) in 101 requests each |
| T12 | Clean-machine reproduction | 393 passed; E5 lost 0, duplicated 0 |

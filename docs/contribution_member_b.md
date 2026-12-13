# Contribution Statement: Member B (Task S6 / D6)

**Role:** Protocol, Persistence and Correctness

| Task | What I did | Evidence |
|---|---|---|
| B1 | Protocol specification | docs/protocol.md |
| B2 | Framing decoder tests and protocol checks | protocol.py, tests/test_protocol.py |
| B3 | Session manager | session.py, tests/test_sessions.py |
| B4 | SQLite WAL store with group commit | store.py, tests/test_store.py |
| B5 | V1 thread-per-connection server | server_threaded.py |
| B6 | Correctness suite on V1 and V3 (34 tests) | tests/test_correctness.py |
| B7 | Test data and fsync benchmark | data/gen_data.py, data/fsync_bench.json |
| B8 | E3 deadline spike (5 seeds) and Nagle / delayed-ACK demonstration with packet captures | experiments/e3_deadline_spike.py, experiments/e3_nagle_demo.py |
| B9 | E5 failures and recovery (5 seeds, 0 lost, 0 duplicated) | experiments/e5_failures.py |
| B10 | Report sections 2, 3 and 4 | docs/report_member_b.md |
| B11 | Live crash and recovery demo | demo/live_demo.py |
| S5 | Viva questions | docs/viva_member_b.md |

Results log: docs/test_results_member_b.md (T1 to T12). 393 automated tests pass.

Commits: 26 (author names UMM-E-Aimen and Umm-e-Aimen, same email). Pull requests: #3 to #11 (9 pull requests).

AI assistance is declared in AI_USAGE.md.
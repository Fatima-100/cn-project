# AI Usage Declaration

Per course and team ground rules, core server, persistence, session, and admission-control logic is hand-written by team members. AI assistance is restricted to boilerplate, tests, and helper scripts, and every use is logged below.

| Date | Member | Tool | Purpose | Files |
| :--- | :--- | :--- | :--- | :--- |
| 2026-12-12 | A | Antigravity (Gemini) | Day-1 repository skeleton, API stubs, CI workflow, and governance templates (A1, A2) | `pyproject.toml`, `.gitignore`, `README.md`, `AI_USAGE.md`, `THIRD_PARTY.md`, `.github/*`, `*.py` stubs, `tests/test_stubs.py`, `experiments/configs/example.yaml`, `docs/*` |
| 2026-12-12 | A | Antigravity (Gemini) | Docker lab topology, NAT router, tc netem & isolation scripts, evidence capture, limits, V3 async server, and unit/integration tests (A3–A7, A12 draft) | `labnet/*`, `Makefile`, `run_all.sh`, `limits.py`, `server_async.py`, `tests/test_limits.py`, `tests/test_server_async.py` |
| 2026-12-12 | A | Antigravity (Gemini) | Experiment runners and configs (E2, E4, E7), analytical model calculations, report draft sections, and tests (A8–A11, A13) | `experiments/e2_burst.py`, `experiments/e4_timewait.py`, `experiments/e7_security.py`, `experiments/configs/e*.yaml`, `docs/model.md`, `docs/report_member_a.md`, `tests/test_experiments_a.py` |
| 2026-12-12 | B | Claude | Drafted protocol spec text and diagrams for B1 | `docs/protocol.md` |

| 2026-12-12 | B | Claude | Implemented session manager (B3), SQLite WAL answer store with group commit (B4) and V1 thread-per-connection server (B5); contract and correctness tests (B3/B4/B6); E3 spike and E5 failure scripts with smoke tests (B8/B9); live demo script and flow (B11). Core modules B3-B5 were AI-written and reviewed by Member B. | `session.py`, `store.py`, `server_threaded.py`, `tests/test_sessions.py`, `tests/test_store.py`, `tests/test_correctness.py`, `experiments/e3_deadline_spike.py`, `experiments/e5_failures.py`, `experiments/configs/e3_deadline_spike.yaml`, `experiments/configs/e5_failures.yaml`, `tests/test_e3_smoke.py`, `tests/test_e5_smoke.py`, `demo/*` |
| 2026-12-12 | B | Claude | Implemented protocol framing: encode/decode, FrameDecoder, chunk_paper, assemble_paper (B2) | `protocol.py` |
| 2026-12-12 | B | Claude | Windows fixes: WAL mode for the sessions DB, tolerant temp-dir cleanup in E5 | `session.py`, `experiments/e5_failures.py` |

| 2026-12-12 | B | Claude | Framing codec and tests (B2); test data generator and fsync benchmark (B7) | `protocol.py`, `tests/test_protocol.py`, `data/*`, `tests/test_data.py` |
| 2026-12-12 | B | Claude | Results-table helper script for E3/E5 | `experiments/summarize_b.py` |

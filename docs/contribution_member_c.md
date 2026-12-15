# Contribution Statement: Member C (Task S6 / D6)

**Name:** Manahil Amin (`@manahilamin587-create`)
**Role:** Load generation, Metrics and Analysis (~30% share)

| Task | What I did | Evidence |
| :--- | :--- | :--- |
| C1 | Client behaviour model: arrival process, auto-save, heartbeat, disconnects, slow readers, retry policy, parameter table, known simplifications | `docs/loadmodel.md` |
| C2 | Asyncio load-generator client for the full protocol: LOGIN, paper download, SAVE/HEARTBEAT/SUBMIT, backoff with jitter, BUSY handling, reconnect + RESUME with idempotent re-send, slow-reader mode | `loadgen/client.py`, `tests/test_loadgen.py` |
| C3 | Multi-process, multi-source-IP launcher with deterministic seeded plans, per-client CSV, summary with Jain's index and per-group stats | `loadgen/launcher.py`, `tests/test_loadgen.py` |
| C5 | `metrics.py`: thread-safe counters, gauges and latency histograms with a 1 Hz CSV and JSONL event log, plus tests | `metrics.py`, `tests/test_metrics.py` |
| C6 | Results pipeline: aggregate seeds, mean and 95% CI (Student's t), tables, bar/CDF/time-series/scaling plots | `experiments/process.py`, `tests/test_process.py` |
| C7 | E1 concurrency comparison: 2 servers x 4 sizes x 5 seeds (40 runs, 0 failed clients), server CPU/memory/thread sampling, V3 single-IP throttling finding | `experiments/e1_concurrency.py`, `experiments/configs/e1_concurrency.yaml`, `tests/test_e1.py` |
| C11 | Analytical model: Little's Law, M/M/1 and M/M/c for the store and servers, dead-peer detection, with predictions vs measurements and model failures | `docs/model.md` (§2, §3, §6) |
| C12 | Report sections 1, 5, 6 (E1 and integration), 7, 9 and 11 | `docs/report_member_c.md` |
| S1/S3 | Stakeholder-requirement matrix and trade-off table with per-stakeholder recommendations | `docs/report_member_c.md` (§1.3, §9) |
| S5 | Viva preparation Q&As (10 own + 5 teammates') | `docs/viva_member_c.md` |

**Done by Member A instead (commit `df92a8c`):** C4 (null-server validation, `docs/loadgen_validation.md`), C8 (E6), C9 (E8) and C10 (V2 `server_pool.py`). The Linux Docker lab for these experiments runs on Member A's machine, so Member A ran and wrote them; I did not write that code and do not claim it. I reviewed the results for the report. My own model predictions for dead-peer detection (`docs/model.md` §6) are compared with E6 in §7 of the report.

All AI assistance is transparently declared in [AI_USAGE.md](../AI_USAGE.md).

# Load-Generator Validation Note (Task C4)

**Scope correction:** The numbers below are historical measurements of the simplified client in `experiments/c4_null_validation.py`. They are not a direct validation of the production multi-process `loadgen.launcher`, and a 500-client result does not establish 2,000-client headroom. The original observations are retained; the broad conclusion below is withdrawn. Current validation evidence belongs with the new Linux campaign and its exact workload/context.

To prove the asyncio load generator (`loadgen/` and `experiments/c4_null_validation.py`) is not the bottleneck during server benchmarks, we ran 500 concurrent simulated clients sending `LOGIN` + 10 `SAVE` RPCs (5,500 total RPCs) against a minimal in-memory null ACK server inside `exam_client_hostel` (Linux Docker container, `ulimit -n 65536`).

| Metric | Measured (Linux Container) | Steady-State Exam Demand (2,000 students, 1 SAVE / 30 s) | Headroom |
| :--- | :---: | :---: | :---: |
| Concurrent clients OK | **500 / 500 (0 failures)** | 2,000 across ≥ 3 client containers | Sufficient |
| Total RPCs completed | **5,500 in 1.737 s** | — | — |
| Sustained throughput | **3,165.5 RPC/s** | 66.7 SAVE/s | **~47× headroom** |
| p50 / p95 / p99 RPC latency | **126.6 / 200.1 / 204.3 ms** | < 1 s target | Within budget |

**Limited conclusion:** The simplified 500-client null RPC workload completed successfully at the stated rate. This observation alone cannot rule out generator CPU, bulk-download parsing or scheduling bottlenecks in E1-E8.

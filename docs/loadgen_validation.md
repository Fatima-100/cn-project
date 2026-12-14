# Load-Generator Validation Note (Task C4)

To prove the asyncio load generator (`loadgen/` and `experiments/c4_null_validation.py`) is not the bottleneck during server benchmarks, we ran 500 concurrent simulated clients sending `LOGIN` + 10 `SAVE` RPCs (5,500 total RPCs) against a minimal in-memory null ACK server inside `exam_client_hostel` (Linux Docker container, `ulimit -n 65536`).

| Metric | Measured (Linux Container) | Steady-State Exam Demand (2,000 students, 1 SAVE / 30 s) | Headroom |
| :--- | :---: | :---: | :---: |
| Concurrent clients OK | **500 / 500 (0 failures)** | 2,000 across ≥ 3 client containers | Sufficient |
| Total RPCs completed | **5,500 in 1.737 s** | — | — |
| Sustained throughput | **3,165.5 RPC/s** | 66.7 SAVE/s | **~47× headroom** |
| p50 / p95 / p99 RPC latency | **126.6 / 200.1 / 204.3 ms** | < 1 s target | Within budget |

**Conclusion:** A single Linux client container sustains >3,100 RPC/s with zero connection errors, confirming that multi-container load generation is not the bottleneck in E1–E8.

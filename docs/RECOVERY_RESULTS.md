# Corrected recovery validation

Five distinct seeds per server, 2,000 clients per trial. Every trial includes a hard crash and 100 lost-ACK disconnects. The 300-second deadline and 5-second RPC timeout are unchanged.

| Server | Seed | Completed | Lost | Duplicated | Content errors | Timer errors | BUSY replies handled | Recovery p95 (s) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| v1_threaded | 1 | 2000 | 0 | 0 | 0 | 0 | 6294 | 8.659 |
| v1_threaded | 2 | 2000 | 0 | 0 | 0 | 0 | 8548 | 9.339 |
| v1_threaded | 3 | 2000 | 0 | 0 | 0 | 0 | 8624 | 9.088 |
| v1_threaded | 4 | 2000 | 0 | 0 | 0 | 0 | 9353 | 9.273 |
| v1_threaded | 5 | 2000 | 0 | 0 | 0 | 0 | 6191 | 8.495 |
| v3_async | 1 | 2000 | 0 | 0 | 0 | 0 | 10151 | 8.800 |
| v3_async | 2 | 2000 | 0 | 0 | 0 | 0 | 1589 | 13.940 |
| v3_async | 3 | 2000 | 0 | 0 | 0 | 0 | 10973 | 9.004 |
| v3_async | 4 | 2000 | 0 | 0 | 0 | 0 | 9238 | 15.332 |
| v3_async | 5 | 2000 | 0 | 0 | 0 | 0 | 7177 | 14.049 |

All 20,000 client exams completed with zero correctness errors. Previous E5 failures remain baseline evidence and are excluded from these results. The selected full report retains the unchanged non-E5 experiments with their original source identities. See `evidence/recovery_change_scope.json` and `docs/RECOVERY_FIX.md`. Other measured performance misses remain disclosed; recovery success is not a guarantee of a grade.

# Recovery retry correction

The recovery experiment client treated a valid BUSY response as a broken connection. It ignored `retry_after_ms`, closed that connection, and added a RESUME round trip. After a failed SAVE or SUBMIT, a successful RESUME also restarted the retry cycle without preserving the original operation's backoff. Under the captured 2,000-client workload, this created avoidable reconnect traffic during recovery.

The corrected E5 client keeps a usable connection on BUSY, waits for the server's retry hint with jittered backoff, and preserves backoff across successful RESUMEs until the original operation is acknowledged. SAVE and SUBMIT retries keep their original session and sequence. Terminal ERR responses fail explicitly instead of looping until the experiment deadline.

The five-minute experiment deadline, five-second RPC timeout, 2,000 clients, 20 answers per client, 5% lost-ACK disconnections, hard crash, three-second outage, packet capture, SQLite FULL/WAL durability and all loss/duplicate/content/timer checks are unchanged. Server, storage and session implementation bytes are unchanged.

Four behavioral regressions cover BUSY on SAVE/SUBMIT, increasing backoff across recovered connections, unchanged SAVE sequence/content, and terminal rejection. The full corrected code suite passed 452 tests and Ruff. Actual JUnit output is `results/verification_recovery_fix/tests.xml`.

Previous E5 runs, including all eight timeouts, remain in `results/final_confirmation`. The corrected five-seed cohort for each server is collected separately in `results/recovery_fixed`; `output/recovery_fixed_status.json` is its explicit acceptance record when finished. Earlier E5 trials are excluded from corrected confidence intervals.

`evidence/recovery_change_scope.json` compares every runtime/configuration file against `output/final-tested-source.zip`: only `experiments/e5_failures.py` changed and `tests/test_e5_retry_policy.py` was added. This permits the unchanged non-E5 measurements to retain their original provenance while E5 uses the corrected client. Full experimental coverage does not imply that every throughput/latency target passes.

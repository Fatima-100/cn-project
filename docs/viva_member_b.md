# Viva Preparation — Member B

## My modules

1. **Why is a length prefix needed?** TCP is a byte stream with no message boundaries, so one `recv` can return half a frame or several frames. The 4-byte length tells the decoder where each frame ends.
2. **Why is the length checked before the body arrives?** An attacker or bug could announce a huge length. Rejecting it from the 4-byte header means we never buffer the body (limit 64 KB).
3. **Why does the ACK wait for the Future?** An ACK means "your answer is safe". The Future completes only after the SQLite COMMIT, so an ACKed answer survives `kill -9`. Test: `test_hard_kill_loses_no_acknowledged_answer`; experiment E5.
4. **How does a retry with the same seq not create a duplicate?** The table has `UNIQUE (session, qid)` and the insert uses `ON CONFLICT ... DO UPDATE ... WHERE excluded.seq > answers.seq`, so only a higher seq changes the row.
5. **What if the ACK is lost?** The client reconnects, sends RESUME, sees what the server holds, and retries the same seq. The server's rules make the retry safe.
6. **Why group commit?** One commit costs about 2 ms whatever its size, so committing 100 answers together costs about 0.05 ms each. In E3 the median SUBMIT time fell from about 4,000 ms to about 30 ms.
7. **What does group commit cost?** A fixed small delay (the 10 ms window) for a single client, and lower fairness (Jain 0.76 to 0.80 against 0.95 to 0.96).
8. **How does the timer survive a restart?** The absolute deadline is stored; at startup the monotonic deadline is rebuilt as now + (deadline − now). At runtime the monotonic clock is used because it never jumps.
9. **Can a student reset the timer by logging in again?** No. `create()` returns the existing session for the same student id (`test_relogin_does_not_reset_timer`).
10. **Why did E3 show no `nodelay` effect?** On loopback the round-trip time is microseconds, so a delayed-ACK stall is not visible and the confidence intervals overlap. On a real network it could differ; the lab pcap would show it.

## Other members' modules

11. **(A) Why is the per-IP connection cap loose (300)?** A whole lab of about 100 students can share one NAT address. A strict per-IP cap would block honest students; the strict limits are per session and per student id.
12. **(A) Which messages are never shed under overload?** SUBMIT and RESUME. New LOGINs are shed first with `BUSY` and `retry_after_ms`.
13. **(A) What TCP options does V3 set on each socket?** `SO_KEEPALIVE` with `TCP_KEEPIDLE`, `TCP_KEEPINTVL`, `TCP_KEEPCNT`, `TCP_NODELAY` (switchable), and `TCP_USER_TIMEOUT` on Linux, plus a configurable listen backlog.
14. **(A) Why does the accept queue matter at the start of an exam?** 2,000 logins in 10 s is 200 connections per second; if the accept queue is full the final ACK is dropped and clients retry the SYN after about 1 s, 3 s, 7 s, which shows as multi-second login delays.
15. **(C) Why validate the load generator against a null echo server?** To prove the generator itself (CPU, ports, file descriptors) is not the bottleneck, otherwise the server results would be invalid.
# B11: Failure-and-recovery demo (10 minutes)

Run: `python demo/live_demo.py` (Enter advances each step). Rehearse twice with `--auto` first.

Use `report/final_report.md` and `results/current` for current measurements. The original member notes contain historical numbers and must not be quoted as current-version results.

| Time | Step | What to say |
|---|---|---|
| 0:00-1:30 | Architecture | One TCP connection per student. Frames are a 4-byte length plus JSON. Server holds sessions and a durable SQLite store. |
| 1:30-2:30 | Step 1: start the server | The ACK for SAVE and SUBMIT is only sent after the answer is committed to disk. This is the durability promise. |
| 2:30-4:00 | Step 2: three students answer | Each answer has a client-chosen `seq`. Show one ACK with `remaining` (server-authoritative timer). |
| 4:00-5:30 | Step 3: **live kill -9** | No clean shutdown. Carol's Q6 was in flight, so nobody knows if it landed. Ask the audience what could go wrong. |
| 5:30-6:30 | Step 4: restart | Same database file, same sessions. |
| 6:30-8:00 | Step 5: RESUME | `held` lists every (qid, seq) the server has. Lost ACKed answers must be 0. |
| 8:00-9:00 | Step 6: retry with the same seq | The server keeps the highest seq per question, so a retry cannot duplicate. Q6 appears once. |
| 9:00-10:00 | Step 7 and numbers | Duplicate SUBMIT is harmless. Quote E5: crash plus 5% disconnects, 0 lost and 0 duplicated, recovery time from results.json. |

Questions to expect:
- *Why not ACK before the commit?* Then an ACK would not prove the answer survives a crash.
- *What if the ACK is lost?* The client retries with the same seq, which is idempotent.
- *What if both the server and the client crash?* The student logs in again, gets the same session and deadline, and RESUME returns what was committed.

Explain these remediation details in the viva:

- The durable submission ledger is authoritative. A second session-state fsync is unnecessary; startup reconciliation restores the cached final state after a crash.
- The persistence queue has a finite bound. SUBMIT/RESUME bypass session request throttling, while hard connection and write-queue limits still apply. BUSY is a retry hint, not a durable ACK.
- E3 waits for preparation to finish before scheduling the five-second deadline window. Its readiness count, actual submission offsets, late attempts and last ACK distinguish a real deadline burst from late setup.
- E5 starts the exam and crash timer after every client has logged in, so the tested reconnecting population is explicit.
- E6 uses the actual routed groups, paced saves and measured per-client goodput. A low latency among successful requests cannot hide failed clients.
- Little's Law uses mean latency and independently integrated occupancy in the same window. A finite-window conservation check is different from validating an M/M/1 latency prediction.
- `tcp_fin_timeout` controls FIN-WAIT-2 behavior; use the captured TIME_WAIT trials to explain what this kernel actually did.
- Declare AI assistance accurately. Each member must review the code and explain their real contribution; the instructor decides whether the core-authorship requirement is satisfied.

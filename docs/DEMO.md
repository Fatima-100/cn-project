# B11: Failure-and-recovery demo (10 minutes)

Run: `python demo/live_demo.py` (Enter advances each step). Rehearse twice with `--auto` first.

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
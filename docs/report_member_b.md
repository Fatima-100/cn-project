# Report Draft Sections — Member B (Task B10)

**Member:** Umme Aiman. **Roll number:** SP25-BSE-137. **Section:** B.

*Ready for peer review and integration into the final report (report/) by Member C (Task C12).*

---

## §2 Background, item 5: Nagle, delayed ACK and durability

### Nagle's algorithm and delayed acknowledgement
Nagle's algorithm (RFC 896) reduces the number of tiny packets on the network. While a sender has unacknowledged data in flight, it holds back further small writes and sends them together once the ACK arrives. Delayed acknowledgement (RFC 1122, section 4.2.3.2) lets the receiver wait briefly before acknowledging, so that the ACK can travel with response data. The RFC allows a delay of up to 500 ms; Linux typically waits tens of milliseconds.

The two mechanisms interact badly in a write-write-read pattern. The second small write is held by Nagle until the first is acknowledged, while the receiver is holding that acknowledgement hoping to piggyback it. Each side waits for the other until the delayed-ACK timer expires, which adds a fixed delay to every request. Setting `TCP_NODELAY` disables Nagle's algorithm and removes the stall. In our servers every reply is encoded as one frame (4-byte header and body together) and the `nodelay` setting is configurable, so we could measure its effect.

### Durability: fsync, WAL and `synchronous=FULL`
The exam server may only acknowledge an answer once it is on stable storage. We store answers in SQLite with write-ahead logging (WAL) and `PRAGMA synchronous=FULL`, so a COMMIT returns only after the log has been flushed to disk with `fsync`. The flush is the dominant cost of a save. On the development machine (Windows 11, 8 CPUs, n = 200 writes) one write plus `fsync` of 4 KB took 2.08 ms on average, and one SQLite commit took 2.12 ms with one answer, 3.01 ms with ten and 4.76 ms with a hundred. The cost per answer therefore falls from 2.12 ms to 0.048 ms when 100 answers share one commit (a factor of about 44). This is the basis for the group-commit policy in section 3.

### What we measured (E3, deadline spike)
All 2,000 clients submit within 5 seconds, with `TCP_NODELAY` on or off and with per-save or group commit (5 seeds, mean ± 95% CI):

| Configuration | SUBMIT p50 (ms) | SUBMIT p95 (ms) | Jain index | Failed |
|---|---|---|---|---|
| nodelay off, group | 29.69 ± 2.86 | 64.38 ± 19.61 | 0.76 ± 0.10 | 0 |
| nodelay on, group | 29.50 ± 1.78 | 51.51 ± 5.32 | 0.80 ± 0.11 | 0 |
| nodelay off, per-save | 3984.45 ± 735.01 | 4599.17 ± 997.74 | 0.96 ± 0.03 | 0 |
| nodelay on, per-save | 4182.75 ± 877.65 | 4773.25 ± 1202.78 | 0.95 ± 0.03 | 0 |

With group commit the p50 is 29.69 ms with Nagle on and 29.50 ms with `TCP_NODELAY`; with per-save it is 3,984 ms against 4,183 ms. In both cases the confidence intervals overlap, so **we could not measure a Nagle or delayed-ACK effect in E3 on loopback**. The large difference comes from the commit policy: group commit lowered the median by roughly 134 to 142 times. Per-save was fairer (Jain 0.95 to 0.96) than group commit (0.76 to 0.80).

### Nagle and delayed ACK: measured evidence
E3 sent each request as a single write, so Nagle's algorithm had nothing to hold back. We also ran a small demonstration (`experiments/e3_nagle_demo.py`) in which the client writes the 4-byte length header and the body as two separate writes and then waits for the reply (write-write-read), 100 requests per setting, and captured the traffic on the Windows 11 loopback adapter with Wireshark's dumpcap (Npcap). In the captures (`results/nagle_nodelay_off.pcapng` with Nagle active, `results/nagle_nodelay_on.pcapng` with `TCP_NODELAY`), every request appears as a 4-byte header segment followed by a body segment: 101 split requests in each capture, including the login. The body followed the header after a median of 0.055 ms (maximum 0.223 ms) with Nagle active and 0.168 ms (maximum 0.504 ms) with `TCP_NODELAY`, so no delayed-ACK wait of tens of milliseconds occurred in either case. Request latency under capture was a mean of 0.323 ms (p50 0.292 ms, p95 0.544 ms, max 0.697 ms) with Nagle active and 0.944 ms (p50 0.915 ms, p95 1.753 ms, max 2.136 ms) with `TCP_NODELAY`; the earlier runs without capture gave 0.352 ms and 0.236 ms. These differences are sub-millisecond, vary from run to run, and include the cost of capturing, so we do not read them as an effect of `TCP_NODELAY`. The delayed-ACK stall described in RFC 896 and RFC 1122 therefore did not appear on Windows loopback. This does not show that the effect is absent elsewhere: it depends on the operating system's delayed-ACK timer (Linux commonly uses a minimum of about 40 ms) and on the round-trip time, which is microseconds on loopback. A packet trace on a Linux host with added delay is the next step.

References: RFC 896; RFC 1122; RFC 9293; SQLite documentation, "Write-Ahead Logging" (sqlite.org/wal.html) and "PRAGMA synchronous" (sqlite.org/pragma.html).

---

## §3 System and protocol design

### Architecture
```mermaid
flowchart LR
    C[Student client] -- "TCP, length-prefixed JSON" --> S[Server V1 threaded / V3 asyncio]
    S --> SM[SessionManager: tokens, state, deadline]
    S --> ST[AnswerStore: queue + single writer thread]
    ST --> DB[(SQLite WAL, synchronous=FULL)]
    SM --> SDB[(sessions table)]
```
Each client keeps one TCP connection. The server is either V1 (one thread per connection, blocking sockets) or V3 (a single asyncio process). Both use the same protocol, session and store modules, so the correctness tests run unchanged against both.

### Framing
TCP is a byte stream and does not preserve message boundaries, so every message is one frame: a 4-byte big-endian length followed by a UTF-8 JSON object. The maximum body is 64 KB. The question paper (about 200 KB) is sent as several `PAPER_CHUNK` frames of 16 KB of raw data, base64-encoded. A receiver buffers incoming bytes until a whole frame is present, so a frame split across reads, or several frames in one read, are both handled. The decoder rejects an oversize length from the 4-byte header alone, without waiting for the body.

### Messages and state machine
| Message | Direction | Fields | Reply |
|---|---|---|---|
| LOGIN | client to server | student_id, credential | LOGIN_OK {session, remaining} |
| GET_PAPER | client to server | session | PAPER_CHUNK {i, n, data} (n frames) |
| SAVE | client to server | session, seq, qid, answer | ACK {seq, remaining} |
| HEARTBEAT | client to server | session | ACK {remaining} |
| SUBMIT | client to server | session, seq | ACK {seq, remaining, final: true} |
| RESUME | client to server | session, last_seq | RESUME_OK {held: [(qid, seq)], remaining} |
| BUSY | server to client | retry_after_ms | (overload) |
| ERR | server to client | code, text | (error) |

A session moves NEW → ACTIVE → SUBMITTED. The first valid request makes it ACTIVE; SAVE, HEARTBEAT and RESUME keep it ACTIVE; a committed SUBMIT makes it SUBMITTED. SUBMITTED is one-way, and a duplicate SUBMIT returns the same final ACK.

### Why an ACK is sent only after the commit
An ACK is a promise to the student that the answer is safe. If the server acknowledged before the data was on disk, a crash could lose an answer the student believes was saved. The store therefore returns a `Future` that completes only after the COMMIT, and the server sends the ACK after that Future completes. Evidence: `test_hard_kill_loses_no_acknowledged_answer` (both flush modes) and experiment E5, where a hard-killed server lost 0 acknowledged answers in 5 of 5 seeds.

### Why the highest seq wins (idempotency)
A lost ACK makes the client retry, so the server will see the same SAVE more than once. The client chooses an increasing `seq` for every SAVE. For each (session, question) the store keeps the answer with the highest `seq`; a SAVE with a lower or equal `seq` changes nothing and still gets a normal ACK, and a duplicate SUBMIT returns the same final ACK. A retry with the same `seq` is therefore always safe. Evidence: `test_duplicate_save_is_idempotent`, `test_stale_lower_seq_does_not_overwrite` and `test_lost_ack_retry_after_reconnect` on both servers, and 0 duplicated answers in E5.

### Why group commit
Each commit costs about 2 ms of disk time (section 2), so 2,000 SUBMITs committed one by one need about 4 seconds of serial disk work, and the last client waits for all the others. A single writer thread therefore collects requests for up to 10 ms (or up to 100 requests) and commits them in one transaction. This preserves the guarantee, because each Future still completes only after the commit, and in E3 it lowered the median SUBMIT time from about 4,000 ms to about 30 ms. The price is a small fixed delay for a single client and lower fairness (Jain 0.76 to 0.80 against 0.95 to 0.96).

### Server-authoritative timer and restart
Remaining time is computed by the server, never trusted from the client. At runtime it uses the monotonic clock, which does not jump when the system clock changes. The absolute deadline is saved with the session, so after a restart the monotonic deadline is rebuilt from it and the student gets no extra time. Logging in again returns the same session, so a re-login cannot reset the timer.

---

## §4 Implementation and testing

### Modules
`protocol.py` (framing and paper chunking), `session.py` (tokens, state machine, deadline), `store.py` (SQLite WAL store, single writer thread, group commit) and `server_threaded.py` (V1, thread per connection). Server V3 (`server_async.py`, Member A) uses the same three modules.

### Automated tests
```
tests/
  test_protocol.py       framing (313 tests)
  test_sessions.py       sessions and timer (10)
  test_store.py          durability and idempotency (15)
  test_correctness.py    end to end on V1 and V3 (34)
  test_data.py, test_e3_smoke.py, test_e5_smoke.py   (3, 2, 1)
```
| File | Tests | What it proves |
|---|---|---|
| test_protocol.py | 313 | a frame split at every byte position decodes correctly; several frames in one read; oversize, zero-length, non-UTF-8, non-JSON and non-object frames are rejected; random bytes only raise `ProtocolError`; the paper is rebuilt exactly |
| test_sessions.py | 10 | 128-bit unique tokens; re-login keeps the same session and deadline; the timer never increases; SUBMITTED is one-way; 50 concurrent creates give one session; sessions and the deadline survive a restart |
| test_store.py | 15 | answers are held and returned; highest seq wins; SUBMIT is durable and idempotent; data survives reopening; many concurrent saves complete; a hard kill loses no acknowledged answer (per-save and group) |
| test_correctness.py | 34 | 17 end-to-end tests, each run on V1 and V3: lifecycle, partial writes, slow reader, duplicates, lost-ACK retry, RESUME, restart, timer, bad frames, unauthorised and unknown requests, 40 concurrent clients with zero lost answers |
| other tests | 6 in my files | test data and the E3 and E5 experiments run end to end |

Result: `pytest` reported **393 passed** and `ruff check .` passed on Windows 11 with Python 3.14.7. GitHub Actions (Ubuntu, Python 3.11) runs `ruff` and `pytest` on every pull request, and the result for pull request #8 was all checks passed on 13 December 2026. A pull request cannot be merged while a check fails.

### Failure and recovery experiment (E5)
200 clients each save 20 answers. About 5% (10 clients) drop the connection right after a SAVE, so their ACK is lost; the V1 server is killed with a hard kill about 5 s in and restarted on the same database; clients reconnect with exponential backoff and jitter, RESUME, and retry the same `seq`. At the end every client checks its answers.

| Seed | Lost | Duplicated | Completed | Recovery p50 (s) | Recovery p95 (s) |
|---|---|---|---|---|---|
| 1 | 0 | 0 | 200 | 4.35 | 4.56 |
| 2 | 0 | 0 | 200 | 4.46 | 4.73 |
| 3 | 0 | 0 | 200 | 3.86 | 4.10 |
| 4 | 0 | 0 | 200 | 4.00 | 4.19 |
| 5 | 0 | 0 | 200 | 4.03 | 4.26 |

No acknowledged answer was lost and none was stored twice in any seed. The measured outage (kill until the server accepted connections) averaged about 3.85 s, and the median client had recovered about 0.1 to 0.5 s after the server came back.

### Limitations
Tests and experiments ran on one Windows laptop over loopback with 200 clients (E5) and 2,000 in-process clients (E3), where the load generator and server share one CPU. A laptop SSD may flush faster or slower than an exam server's disk. Synthetic clients do not reproduce real student behaviour. The Nagle demonstration shows no stall on Windows loopback in either capture, and no Linux packet trace was obtained. The full results log is in `docs/test_results_member_b.md`.

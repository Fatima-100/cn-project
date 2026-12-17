# Online-Exam Protocol Specification (v1.0)

Owner: Member B (Task B1). Implemented in `protocol.py` (B2), `session.py` (B3), `store.py` (B4).

## 1. Transport and framing

- Transport: one TCP connection per client. A client may reconnect and RESUME.
- Every message is one **frame**:

| Bytes | Content |
| --- | --- |
| 0-3 | Unsigned 32-bit length `N`, big-endian |
| 4 to 4+N-1 | UTF-8 JSON object (the body), exactly `N` bytes |

- Maximum body size: **64 KB (65,536 bytes)**. A frame with `N` greater than 65,536 is rejected and the connection is closed with `ERR BAD_FRAME`.
- `N = 0`, invalid UTF-8, invalid JSON, or a body that is not a JSON object is also `BAD_FRAME`.
- The JSON body is **flat**: it has a `"type"` field plus the message fields. Example:
  `{"type": "SAVE", "session": "ab12...", "seq": 7, "qid": "Q3", "answer": "B"}`
- TCP is a byte stream, so a frame may arrive split across reads or several frames may arrive in one read. Receivers must buffer until a full frame is available (`FrameDecoder`).
- The question paper is sent as several `PAPER_CHUNK` frames. Each chunk carries up to 16 KB of raw bytes, base64-encoded in `data`.

## 2. Messages

### 2.1 Client to server

| Type | Fields | Reply |
| --- | --- | --- |
| `LOGIN` | `student_id` (string), `credential` (string) | `LOGIN_OK` |
| `GET_PAPER` | `session` (string) | `PAPER_CHUNK` x n |
| `SAVE` | `session` (string), `seq` (int >= 1), `qid` (string), `answer` (string) | `ACK` |
| `HEARTBEAT` | `session` (string) | `ACK` |
| `SUBMIT` | `session` (string), `seq` (int >= 1) | `ACK` with `final: true` |
| `RESUME` | `session` (string), `last_seq` (int >= 0) | `RESUME_OK` |

### 2.2 Server to client

| Type | Fields | Meaning |
| --- | --- | --- |
| `LOGIN_OK` | `session` (string, 128-bit token as 32 hex chars), `remaining` (number, seconds), `last_seq` (int, highest persisted seq so a new device continues safely) | Login accepted |
| `PAPER_CHUNK` | `i` (int, 0-based index), `n` (int, total chunks), `data` (base64 string) | One piece of the paper |
| `ACK` | `seq` (int, echoed; absent for HEARTBEAT), `remaining` (number, seconds), `final` (bool, only on SUBMIT) | Request done. For SAVE and SUBMIT it is sent **only after the answer is durably committed** |
| `RESUME_OK` | `held` (list of `[qid, seq]`), `remaining` (number, seconds) | Answers the server holds for this session |
| `BUSY` | `retry_after_ms` (int) | Server overloaded; client waits then retries |
| `ERR` | `code` (string), `text` (string) | Request failed |

`remaining` is always computed by the server (server-authoritative timer). Clients must not trust their own clock.

## 3. Error codes

| Code | When | Connection |
| --- | --- | --- |
| `BAD_FRAME` | Oversize, malformed or non-object frame | Closed |
| `BAD_REQUEST` | Missing or invalid field (for example empty `student_id`) | Stays open |
| `UNAUTHORIZED` | Session token missing or unknown on a request that needs one | Stays open |
| `INVALID_SESSION` | RESUME with an unknown session token | Stays open |
| `UNKNOWN_TYPE` | Message type not supported | Stays open |
| `PRE_LOGIN_TIMEOUT` | No successful LOGIN before the pre-login deadline | Closed |
| `ALREADY_SUBMITTED` | SAVE after the session is SUBMITTED (proposed; enforced in session/store) | Stays open |
| `DEADLINE_PASSED` | SAVE or SUBMIT after the deadline (proposed; enforced in session/store) | Stays open |

## 4. Session state machine

```mermaid
stateDiagram-v2
    [*] --> NEW: session.create(student_id)
    NEW --> ACTIVE: first valid request
    ACTIVE --> ACTIVE: SAVE / HEARTBEAT / RESUME
    ACTIVE --> SUBMITTED: SUBMIT committed
    SUBMITTED --> SUBMITTED: duplicate SUBMIT (same final ACK)
    SUBMITTED --> [*]
```

- `SUBMITTED` is one-way: it never goes back to `ACTIVE`.
- The deadline is an absolute time stored with the session. At runtime remaining time uses a monotonic clock, so system clock changes do not affect it. After a server restart the stored absolute deadline is used.

## 5. Idempotency and durability rules

1. `seq` is chosen by the client and increases with each SAVE or SUBMIT in a session.
2. For each `(session, qid)` the server keeps the answer with the **highest `seq`**. A SAVE with a lower or equal `seq` than the stored one changes nothing and still gets a normal ACK.
3. A duplicate SAVE (same `seq`) returns the same ACK again. It never changes state twice.
4. `SUBMIT` sets a one-way flag. A duplicate SUBMIT returns the same final ACK.
5. The server sends `ACK` for SAVE and SUBMIT only **after the commit is durable**. So if the client received an ACK, the answer survives a server crash.
6. If the client gets no ACK (lost reply, timeout, disconnect), it retries with the **same `seq`**. Rules 2-4 make this safe.

The `submissions` table in the answer store is the authoritative durable finalization ledger. After its FULL/WAL commit succeeds, the server updates the session-state cache without a second fsync. On startup, the cache is reconciled from that ledger before accepting requests. A crash between the commit and cache update therefore preserves finalization and continues to reject later SAVE operations. Session tokens and absolute deadlines still persist before LOGIN_OK.

## 6. Resume

After a disconnect the client opens a new connection and sends `RESUME {session, last_seq}`, where `last_seq` is the highest `seq` it saw ACKed. The server replies with `held`, the `(qid, seq)` pairs it has stored. For each question, the client resends its latest answer if the server's sequence for that question is lower or absent. A global sequence watermark cannot establish that every question is held. The server closes any older connection for the same session.

## 7. Overload behaviour

- When overloaded the server replies `BUSY {retry_after_ms}`. The client waits at least that long, adds random jitter, and doubles its backoff on repeated BUSY.
- Priority rule: **SUBMIT and RESUME bypass session request throttling.** Hard connection and persistence-queue bounds still apply; an overloaded durable write receives BUSY and must be retried. A final ACK is never issued before the durable commit.

## 8. Liveness

- The client sends `HEARTBEAT` periodically (suggested every 30 s).
- The server closes a connection that is idle for longer than its read timeout (default 90 s).
- Kernel TCP keep-alive is also enabled (60 s idle + 3 probes x 10 s = 90 s to detect a dead peer).

## 9. Message sequences

### 9.1 Login and paper download

```mermaid
sequenceDiagram
    participant C as Client
    participant S as Server
    C->>S: LOGIN {student_id, credential}
    S-->>C: LOGIN_OK {session, remaining}
    C->>S: GET_PAPER {session}
    S-->>C: PAPER_CHUNK {i:0, n, data}
    S-->>C: PAPER_CHUNK {i:1, n, data}
    S-->>C: PAPER_CHUNK {i:n-1, n, data}
```

### 9.2 Save with a lost ACK

```mermaid
sequenceDiagram
    participant C as Client
    participant S as Server
    participant D as Store
    C->>S: SAVE {seq:7, qid:Q3, answer:B}
    S->>D: save (commit)
    D-->>S: durable
    S--xC: ACK {seq:7} (lost)
    Note over C: timeout, no ACK
    C->>S: SAVE {seq:7, qid:Q3, answer:B} (same seq)
    S->>D: save (same seq, no change)
    S-->>C: ACK {seq:7, remaining}
```

### 9.3 Resume after disconnect

```mermaid
sequenceDiagram
    participant C as Client
    participant S as Server
    C->>S: SAVE {seq:8, qid:Q4, answer:C}
    Note over C,S: connection drops
    C->>S: new connection, RESUME {session, last_seq:7}
    S-->>C: RESUME_OK {held:[[Q1,1],[Q3,7]], remaining}
    Note over C: seq 8 not in held, resend
    C->>S: SAVE {seq:8, qid:Q4, answer:C}
    S-->>C: ACK {seq:8, remaining}
```

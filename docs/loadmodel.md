# Client Behaviour Model (Task C1)

Owner: Member C. This document describes what the load generator (`loadgen/client.py`, `loadgen/launcher.py`) actually does, so every number in the report can be traced to a parameter. Defaults are the `ClientParams` dataclass; the E1 values are in `experiments/configs/e1_concurrency.yaml`.

## 1. Population and path profiles
- `n_clients` simulated students, ids `S0001 ... S<N>`. The credential is derived from the id; the server does not check it.
- Each client gets a group by `profile_mix` (default campus 50% / broadband 30% / mobile 20%), drawn from the seeded RNG.
- **The group is a label only.** On the loopback runs (E1) all groups see the same path. Realistic delay and loss (`tc netem`: campus about 4 ms, broadband about 30 ms, mobile about 120 ms RTT with 2% loss) exist only in the Docker lab (Member A), where the client of each group runs in its own container.

## 2. Arrival process
- `arrival_dist: uniform` (default): sorted uniform start offsets over `arrival_s`. `arrival_dist: poisson`: exponential inter-arrival times with rate `n_clients / arrival_s`.
- `arrival_s` is configurable (10 s hard burst, 60 s relaxed). **E1 uses 10 s only**; the 60 s variant was not run.
- Everything is derived from `seed`: the plan (`plan_clients`) is deterministic, and each client has its own RNG seeded from the plan.

## 3. Life of one client
1. Connect (TCP_NODELAY on by default, optional source IP), `LOGIN`, `GET_PAPER` (about 200 KB in 16 KB `PAPER_CHUNK` frames).
2. Exam loop for `exam_s` seconds (or until `submit_at_s` if set, for a deadline spike):
   - `SAVE` every `autosave_s` x U(1 - jitter, 1 + jitter) seconds, with an increasing `seq`, a random question `Q1..Q<n_questions>` and an answer `A`-`D`.
   - `HEARTBEAT` every `heartbeat_s` seconds (first one after U(0.5, 1.0) x `heartbeat_s`).
3. `SUBMIT` with the next `seq`; success needs `ACK` with `final: true`.

Message sizes: answers are one character, so SAVE and HEARTBEAT frames are small (well under 200 bytes). The paper download is the only large transfer. **The think-time parameter `think_mean_s` is accepted but not used** by the current client: the save cadence comes from the auto-save timer.

## 4. Faults, retries and slow clients
- **Random disconnect.** With probability `disconnect_prob` (default 5%) a client closes its socket once, at a random point between 20% and 70% of the exam, waits 0.2-1.0 s, then reconnects on its next request.
- **Reconnect and RESUME.** After a reconnect the client sends `RESUME(last_acked_seq)`. Any SAVE the server reports as not held is re-sent with the **same** `seq` (idempotent by protocol).
- **Retry rule.** On a timeout (`request_timeout_s`) or connection error the same request is re-sent after a backoff `delay = min(cap, base x 2^k) x U(0.5, 1.5)` with `base = 0.5 s`, `cap = 30 s`, at most `max_attempts = 8` attempts.
- **BUSY.** The client waits at least `retry_after_ms` before retrying (never shorter than its own backoff).
- **Slow readers.** A fraction `slow_reader_frac` of clients read the paper 512 bytes at a time with a 50 ms pause between reads (about 10 KB/s, roughly 20-25 s for 200 KB) to hold server send buffers. E1 sets this to 0 so the concurrency comparison is not stretched; flow control is the subject of E8.

## 5. Source addresses
`source_ips` in the config (a list, or a dict per group) makes clients bind to different local addresses, round-robin. This matters because V3 caps connections per source IP (300) and would otherwise throttle a single-IP generator (see the E1 note in `docs/report_member_c.md`). `experiments/e1_concurrency.py` spreads clients over 16 loopback addresses (`127.0.0.2 ... 127.0.0.17`) by default.

## 6. Parameters (scenario YAML)
| Key | Default | Meaning |
| :--- | :---: | :--- |
| `n_clients` | 100 | simulated students |
| `arrival_s`, `arrival_dist` | 10, `uniform` | arrival window and distribution (`uniform`, `poisson`) |
| `profile_mix` | 50/30/20 | campus / broadband / mobile labels |
| `source_ips` | none | local addresses to bind clients to |
| `seed` | 1 | RNG seed for plan and clients |
| `client.exam_s` | 60 (E1: 20) | seconds in the exam loop |
| `client.autosave_s`, `autosave_jitter` | 30 (E1: 5), 0.2 | SAVE period and relative jitter |
| `client.heartbeat_s` | 15 (E1: 5) | HEARTBEAT period |
| `client.disconnect_prob` | 0.05 | probability of one random disconnect |
| `client.slow_reader_frac` | 0.05 (E1: 0) | fraction of slow readers |
| `client.request_timeout_s` | 10 (E1: 15) | per-request timeout |
| `client.backoff_base_s`, `backoff_cap_s`, `max_attempts` | 0.5, 30, 8 | retry policy |
| `client.nodelay` | true | `TCP_NODELAY` on client sockets |
| `client.submit_at_s` | none | absolute submit time for a deadline spike |
| `client.n_questions` | 20 | question id range |
| `client.think_mean_s` | 20 | accepted, **not used** |

## 7. Known simplifications (for the limitations section)
- Answers are tiny and uniformly random; real students pause, change answers and send larger payloads.
- One random disconnect per affected client; no flapping links or roaming between networks.
- Loopback runs have no propagation delay or loss; the profile mix is only meaningful in the Docker lab.
- The generator runs on the same host as the server, so it competes for CPU (see §5.4 of the report).

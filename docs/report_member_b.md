# Report Draft Sections — Member B (Task B10)

*Ready for peer review and integration into the final report (report/) by Member C (Task C12).*


## §2 Background, item 5: Nagle, delayed ACK and durability
## §3 System and protocol design
Architecture. [Draw a box diagram: clients – server – SessionManager – AnswerStore writer thread – SQLite]. Name V1 and V3.
Framing. [Why a length prefix: TCP has no message boundaries. Limits: 64 KB frame, 16 KB paper chunk.]
Messages and state machine. Copy the message table and the state diagram from docs/protocol.md.
Durable ACK. [ACK is sent only after the commit. Because …. Evidence: restart test passes, E5 lost = 0.]
Idempotency by highest seq. [A retry after a lost ACK is safe because …. Evidence: the two tests above, E5 duplicated = 0.]
Group commit. [Many answers share one fsync. Evidence: batch 1 = [x] ms per answer, batch 100 = [y] ms per answer from fsync_bench.json; E3 per-save p50 ≈ 4,000 ms against group ≈ 30 ms.]
Timer. [Monotonic at runtime, absolute deadline persisted, so a restart gives no extra time.]
## §4 Implementation and testing
tests/
  test_protocol.py       framing, partial reads, oversize, fuzz, paper chunks
  test_sessions.py       session state machine, timer, restart survival
  test_store.py          durability, group commit, idempotency
  test_correctness.py    end-to-end, run against V1 and V3
  test_e3_smoke.py       E3 spike runs
  test_e5_smoke.py       E5 crash and recovery runs
  test_data.py           generated data is correct
"""Asyncio exam client implementing the full protocol (Owner: Member C, Task C2).

One ``run_client`` call simulates one student:

    connect -> LOGIN -> GET_PAPER -> loop { think, SAVE (auto-save) , HEARTBEAT } -> SUBMIT

Behaviour comes from docs/loadmodel.md (``ClientParams``):
- exponential think time, auto-save every ~30 s +/- jitter, heartbeat every H s;
- lost/slow ACK -> retry the SAME seq (protocol rules 5 and 6);
- BUSY -> wait at least retry_after_ms, then exponential backoff with jitter;
- disconnect (random drop, or server closed us) -> reconnect with backoff, send RESUME(last_seq),
  re-send any SAVE the server does not hold;
- optional slow reader (reads the paper very slowly, to exercise flow control);
- optional deadline spike: submit at a fixed offset instead of at the end of the exam.

Each client returns a ``ClientRecord`` with connect time, per-request latencies, retries and
errors, so the launcher and the results pipeline can aggregate them.
"""

from __future__ import annotations

import asyncio
import base64
import random
import socket
import time
from dataclasses import dataclass, field
from typing import Any

import protocol
from protocol import FrameDecoder


@dataclass
class ClientParams:
    """Client behaviour parameters (scenario YAML keys, see docs/loadmodel.md)."""

    exam_s: float = 60.0  # how long this client stays in the exam before SUBMIT
    think_mean_s: float = 20.0
    autosave_s: float = 30.0
    autosave_jitter: float = 0.2
    heartbeat_s: float = 15.0
    disconnect_prob: float = 0.05
    slow_reader: bool = False
    slow_reader_delay_s: float = 0.05  # sleep between reads when slow
    nodelay: bool = True
    request_timeout_s: float = 10.0
    backoff_base_s: float = 0.5
    backoff_cap_s: float = 30.0
    max_attempts: int = 8
    n_questions: int = 20
    submit_at_s: float | None = None  # deadline spike: absolute offset (from exam start) to submit


@dataclass
class ClientRecord:
    student_id: str
    group: str = "campus"
    ok: bool = False
    connect_ms: float | None = None
    login_ms: float | None = None
    paper_ms: float | None = None
    submit_ms: float | None = None
    latencies_ms: dict[str, list[float]] = field(default_factory=dict)
    saves_acked: int = 0
    retries: int = 0
    busy: int = 0
    reconnects: int = 0
    errors: list[str] = field(default_factory=list)
    final_seq: int = 0
    held_after_resume: int = 0

    def add_latency(self, kind: str, ms: float) -> None:
        self.latencies_ms.setdefault(kind, []).append(ms)


class _Conn:
    """One TCP connection with framing and request/response helpers."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader = reader
        self.writer = writer
        self.dec = FrameDecoder()
        self.pending: list[dict[str, Any]] = []

    async def send(self, msg_type: str, **fields: Any) -> None:
        self.writer.write(protocol.encode(msg_type, fields))
        await self.writer.drain()

    async def recv(self, timeout: float, slow_delay: float = 0.0) -> dict[str, Any]:
        while not self.pending:
            if slow_delay:
                await asyncio.sleep(slow_delay)
            size = 512 if slow_delay else 4096
            data = await asyncio.wait_for(self.reader.read(size), timeout)
            if not data:
                raise ConnectionError("server closed the connection")
            self.pending.extend(self.dec.feed(data))
        return self.pending.pop(0)

    async def request(self, msg_type: str, timeout: float, **fields: Any) -> dict[str, Any]:
        await self.send(msg_type, **fields)
        return await self.recv(timeout)

    def close(self) -> None:
        try:
            self.writer.close()
        except Exception:  # noqa: BLE001 - best effort
            pass


async def _open(
    host: str, port: int, nodelay: bool, source_ip: str | None, timeout: float
) -> _Conn:
    local = (source_ip, 0) if source_ip else None
    reader, writer = await asyncio.wait_for(
        asyncio.open_connection(host, port, local_addr=local), timeout
    )
    sock = writer.get_extra_info("socket")
    if sock is not None:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1 if nodelay else 0)
    return _Conn(reader, writer)


def _backoff(attempt: int, p: ClientParams, rng: random.Random, floor_s: float = 0.0) -> float:
    """delay_k = min(cap, base * 2^k) * U(0.5, 1.5), but never below the server's retry hint."""
    d = min(p.backoff_cap_s, p.backoff_base_s * (2**attempt)) * rng.uniform(0.5, 1.5)
    return max(d, floor_s)


async def run_client(
    host: str,
    port: int,
    student_id: str,
    params: ClientParams | None = None,
    rng: random.Random | None = None,
    group: str = "campus",
    source_ip: str | None = None,
    metrics: Any | None = None,
    start_delay_s: float = 0.0,
) -> ClientRecord:
    """Simulate one student for the whole exam. Never raises: failures go in the record."""
    p = params or ClientParams()
    rng = rng or random.Random(student_id)
    rec = ClientRecord(student_id=student_id, group=group)

    def inc(name: str) -> None:
        if metrics is not None:
            metrics.inc(name)

    def obs(kind: str, ms: float) -> None:
        rec.add_latency(kind, ms)
        if metrics is not None:
            metrics.observe(f"client_{kind}_ms", ms)

    if start_delay_s > 0:
        await asyncio.sleep(start_delay_s)

    conn: _Conn | None = None
    session = ""
    seq = 0
    answers: dict[int, tuple[str, str]] = {}  # seq -> (qid, answer) sent and ACKed or in flight
    acked_up_to = 0
    terminal_save_errors = 0

    async def connect_with_retry(first: bool) -> bool:
        nonlocal conn
        for attempt in range(p.max_attempts):
            t0 = time.monotonic()
            try:
                conn = await _open(host, port, p.nodelay, source_ip, p.request_timeout_s)
                if first and rec.connect_ms is None:
                    rec.connect_ms = (time.monotonic() - t0) * 1000.0
                    obs("connect", rec.connect_ms)
                return True
            except (OSError, TimeoutError) as exc:
                rec.retries += 1
                inc("client_connect_retries")
                rec.errors.append(f"connect:{type(exc).__name__}")
                await asyncio.sleep(_backoff(attempt, p, rng))
        return False

    async def call(msg_type: str, kind: str, **fields: Any) -> dict[str, Any] | None:
        """Request/response with BUSY handling and reconnect+RESUME on connection loss.

        SAVE/SUBMIT retried with the same seq is safe (protocol section 5).
        """
        nonlocal conn
        call_started = time.monotonic()
        for attempt in range(p.max_attempts):
            if conn is None:
                if not await connect_with_retry(first=False):
                    return None
                rec.reconnects += 1
                inc("client_reconnects")
                if session and not await _resume():
                    # A timed-out RESUME may still have a late reply in flight.
                    # Discard the stream before another RPC can consume that reply.
                    conn.close()
                    conn = None
                    rec.retries += 1
                    inc("client_resume_retries")
                    await asyncio.sleep(_backoff(attempt, p, rng))
                    continue
            try:
                assert conn is not None
                reply = await conn.request(msg_type, p.request_timeout_s, **fields)
            except (OSError, ConnectionError, TimeoutError, protocol.ProtocolError) as exc:
                rec.retries += 1
                inc("client_retries")
                rec.errors.append(f"{msg_type}:{type(exc).__name__}")
                if conn is not None:
                    conn.close()
                conn = None
                await asyncio.sleep(_backoff(attempt, p, rng))
                continue
            if reply.get("type") == "BUSY":
                rec.busy += 1
                inc("client_busy")
                await asyncio.sleep(
                    _backoff(attempt, p, rng, floor_s=reply.get("retry_after_ms", 0) / 1000.0)
                )
                continue
            elapsed_ms = (time.monotonic() - call_started) * 1000.0
            obs(kind + ("_error" if reply.get("type") == "ERR" else ""), elapsed_ms)
            return reply
        return None

    async def _resume() -> bool:
        assert conn is not None
        try:
            r = await conn.request(
                "RESUME", p.request_timeout_s, session=session, last_seq=acked_up_to
            )
        except (OSError, ConnectionError, TimeoutError, protocol.ProtocolError):
            return False
        if r.get("type") != "RESUME_OK":
            rec.errors.append(f"RESUME:{r.get('type')}:{r.get('code')}")
            return False
        held = {str(q): int(s) for q, s in r.get("held", [])}
        rec.held_after_resume = len(held)
        # Re-send in-flight answers the server does not hold (same seq -> idempotent).
        latest = {qid: (s, ans) for s, (qid, ans) in sorted(answers.items())}
        for qid, (s, ans) in latest.items():
            if held.get(qid, 0) < s:
                try:
                    reply = await conn.request(
                        "SAVE", p.request_timeout_s, session=session, seq=s, qid=qid, answer=ans
                    )
                    if reply.get("type") != "ACK" or reply.get("seq") != s:
                        rec.errors.append(f"REPLAY:{reply.get('type')}:{reply.get('code')}")
                        return False
                except (OSError, ConnectionError, TimeoutError):
                    return False
        return True

    # ---- login -----------------------------------------------------------------------
    if not await connect_with_retry(first=True):
        inc("client_failed")
        return rec
    t0 = time.monotonic()
    reply = await call("LOGIN", "login", student_id=student_id, credential="pw" + student_id[1:])
    if not reply or reply.get("type") != "LOGIN_OK":
        rec.errors.append(f"LOGIN:{reply}")
        inc("client_failed")
        if conn is not None:
            conn.close()
        return rec
    session = reply["session"]
    seq = acked_up_to = int(reply.get("last_seq", 0))
    rec.login_ms = (time.monotonic() - t0) * 1000.0

    # ---- paper download (optionally as a slow reader) ----------------------------------
    paper_complete = False
    seen_chunks: set[int] = set()
    t0 = time.monotonic()
    assert conn is not None
    try:
        await conn.send("GET_PAPER", session=session)
        got = 0
        n = 1
        while got < n:
            chunk = await conn.recv(
                max(p.request_timeout_s, 30.0), p.slow_reader_delay_s if p.slow_reader else 0.0
            )
            if chunk.get("type") == "BUSY":
                rec.busy += 1
                await asyncio.sleep(chunk.get("retry_after_ms", 500) / 1000.0)
                await conn.send("GET_PAPER", session=session)
                continue
            if chunk.get("type") != "PAPER_CHUNK":
                rec.errors.append(f"PAPER:{chunk.get('type')}")
                break
            total = chunk["n"]
            idx = chunk["i"]
            if (not isinstance(total, int) or isinstance(total, bool) or total < 1
                    or not isinstance(idx, int) or isinstance(idx, bool)
                    or idx < 0 or idx >= total or idx in seen_chunks
                    or (seen_chunks and total != n)):
                raise protocol.ProtocolError("Inconsistent or duplicate paper chunk")
            base64.b64decode(chunk["data"], validate=True)
            seen_chunks.add(idx)
            n = total
            got += 1
        paper_complete = got == n and seen_chunks == set(range(n))
        if not paper_complete:
            conn.close()
            conn = None
        rec.paper_ms = (time.monotonic() - t0) * 1000.0
        obs("paper", rec.paper_ms)
    except (OSError, ConnectionError, TimeoutError, protocol.ProtocolError,
            ValueError, KeyError, TypeError) as exc:
        rec.errors.append(f"PAPER:{type(exc).__name__}")
        conn.close()
        conn = None

    # ---- exam loop -------------------------------------------------------------------
    exam_start = time.monotonic()
    submit_offset = p.submit_at_s if p.submit_at_s is not None else p.exam_s
    jit = (1 - p.autosave_jitter, 1 + p.autosave_jitter)
    next_save = exam_start + p.autosave_s * rng.uniform(*jit)
    next_hb = exam_start + p.heartbeat_s * rng.uniform(0.5, 1.0)
    will_drop = rng.random() < p.disconnect_prob
    drop_at = exam_start + submit_offset * rng.uniform(0.2, 0.7)
    dropped = False

    while time.monotonic() - exam_start < submit_offset:
        now = time.monotonic()
        wake = min(next_save, next_hb, exam_start + submit_offset)
        if will_drop and not dropped:
            wake = min(wake, drop_at)
        await asyncio.sleep(max(0.0, wake - now))
        now = time.monotonic()
        if will_drop and not dropped and now >= drop_at:
            dropped = True  # abrupt disconnect: next request reconnects + RESUME
            if conn is not None:
                conn.close()
                conn = None
            inc("client_dropped")
            await asyncio.sleep(rng.uniform(0.2, 1.0))
            continue
        if now >= next_save and now < exam_start + submit_offset:
            seq += 1
            qid = f"Q{rng.randint(1, p.n_questions)}"
            ans = rng.choice("ABCD")
            answers[seq] = (qid, ans)
            r = await call("SAVE", "save", session=session, seq=seq, qid=qid, answer=ans)
            if r and r.get("type") == "ACK" and r.get("seq") == seq:
                acked_up_to = max(acked_up_to, seq)
                rec.saves_acked += 1
            elif r:
                terminal_save_errors += 1
                rec.errors.append(f"SAVE:{r.get('type')}:{r.get('code')}")
            else:
                terminal_save_errors += 1
                rec.errors.append("SAVE:NO_REPLY")
            next_save = time.monotonic() + p.autosave_s * rng.uniform(*jit)
        if now >= next_hb and now < exam_start + submit_offset:
            await call("HEARTBEAT", "heartbeat", session=session)
            next_hb = time.monotonic() + p.heartbeat_s

    # ---- submit ----------------------------------------------------------------------
    seq += 1
    t0 = time.monotonic()
    r = await call("SUBMIT", "submit", session=session, seq=seq)
    if r and r.get("type") == "ACK" and r.get("final") and r.get("seq") == seq:
        rec.submit_ms = (time.monotonic() - t0) * 1000.0
        rec.final_seq = seq
        if terminal_save_errors == 0 and paper_complete:
            rec.ok = True
            inc("client_ok")
        else:
            inc("client_failed")
    else:
        rec.errors.append(f"SUBMIT:{r}")
        inc("client_failed")
    if conn is not None:
        conn.close()
    return rec

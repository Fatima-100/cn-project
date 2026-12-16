"""Integration tests for Task A7: V3 asyncio server (server_async.py).

Uses lightweight in-memory doubles for Member B's protocol/session/store and
Member C's metrics so Member A can verify V3 end-to-end before B/C finish their tasks.
"""

from __future__ import annotations

import asyncio
import json
import struct
import time
from concurrent.futures import Future
from typing import Any

from limits import AdmissionController, LimitsConfig
from server_async import ExamAsyncServer, ServerConfig
from session import Session, SessionState


class _MockProtocol:
    """Implements Task Book §3 framing: 4-byte big-endian length + UTF-8 JSON."""

    MAX_FRAME_SIZE = 64 * 1024

    @staticmethod
    def encode(msg_type: str, payload: dict[str, Any] | None = None) -> bytes:
        body = {"type": msg_type, **(payload or {})}
        raw = json.dumps(body).encode("utf-8")
        return struct.pack(">I", len(raw)) + raw

    class FrameDecoder:
        def __init__(self) -> None:
            self._buf = bytearray()

        def feed(self, data: bytes) -> list[dict[str, Any]]:
            self._buf.extend(data)
            out: list[dict[str, Any]] = []
            while len(self._buf) >= 4:
                length = struct.unpack(">I", self._buf[:4])[0]
                if length > _MockProtocol.MAX_FRAME_SIZE:
                    raise ValueError("Frame exceeds 64 KB")
                if len(self._buf) < 4 + length:
                    break
                raw = bytes(self._buf[4 : 4 + length])
                del self._buf[: 4 + length]
                out.append(json.loads(raw.decode("utf-8")))
            return out


class _MockSessionManager:
    def __init__(self, exam_duration_s: float = 3600.0) -> None:
        self._sessions: dict[str, Session] = {}
        self._duration = exam_duration_s
        self._counter = 0

    def create(self, student_id: str) -> Session:
        self._counter += 1
        token = f"tok-{student_id}-{self._counter}"
        now_m = time.monotonic()
        sess = Session(
            token=token,
            student_id=student_id,
            state=SessionState.ACTIVE,
            deadline_epoch=time.time() + self._duration,
            deadline_monotonic=now_m + self._duration,
        )
        self._sessions[token] = sess
        return sess

    def lookup(self, token: str) -> Session | None:
        return self._sessions.get(token)

    def resume(self, token: str, last_seq: int) -> dict[str, Any]:
        return {"token": token, "last_seq": last_seq}

    def mark_submitted(self, token: str) -> None:
        self._sessions[token].state = SessionState.SUBMITTED

    def remaining(self, token: str) -> float:
        sess = self._sessions[token]
        return max(0.0, round(sess.deadline_monotonic - time.monotonic(), 2))


class _MockStore:
    """Simulates group-commit Future completion."""

    def __init__(self, defer_commit: bool = False) -> None:
        self.defer_commit = defer_commit
        self.pending_futures: list[Future[None]] = []
        self.saved: dict[str, dict[str, tuple[int, str]]] = {}
        self.submitted: set[str] = set()

    def save(self, session: str, qid: str, seq: int, answer: str) -> Future[None]:
        fut: Future[None] = Future()
        self.saved.setdefault(session, {})[qid] = (seq, answer)
        if self.defer_commit:
            self.pending_futures.append(fut)
        else:
            fut.set_result(None)
        return fut

    def held(self, session: str) -> list[list[Any]]:
        return [[qid, seq] for qid, (seq, _ans) in self.saved.get(session, {}).items()]

    def mark_submitted(self, session: str, seq: int) -> Future[None]:
        fut: Future[None] = Future()
        self.submitted.add(session)
        fut.set_result(None)
        return fut

    def is_submitted(self, session: str) -> bool:
        return session in self.submitted

    def flush_all(self) -> None:
        while self.pending_futures:
            self.pending_futures.pop(0).set_result(None)


async def _read_msg(reader: asyncio.StreamReader) -> dict[str, Any]:
    hdr = await asyncio.wait_for(reader.readexactly(4), timeout=2.0)
    length = struct.unpack(">I", hdr)[0]
    body = await asyncio.wait_for(reader.readexactly(length), timeout=2.0)
    return json.loads(body.decode("utf-8"))


async def _send_msg(
    writer: asyncio.StreamWriter, msg_type: str, payload: dict[str, Any]
) -> None:
    writer.write(_MockProtocol.encode(msg_type, payload))
    await writer.drain()


def test_v3_full_exam_lifecycle() -> None:
    """Verify LOGIN -> GET_PAPER -> SAVE -> HEARTBEAT -> RESUME -> SUBMIT on V3."""

    async def _run() -> None:
        store = _MockStore()
        server = ExamAsyncServer(
            session_mgr=_MockSessionManager(),
            store=store,
            protocol=_MockProtocol,
            config=ServerConfig(
                host="127.0.0.1",
                port=0,
                paper_bytes=b"A" * 40_000,
                paper_chunk_size=16_384,
            ),
        )
        await server.start()
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", server.bound_port)

            # 1. LOGIN
            await _send_msg(writer, "LOGIN", {"student_id": "s100", "credential": "pw"})
            login_ok = await _read_msg(reader)
            assert login_ok["type"] == "LOGIN_OK"
            token = login_ok["session"]
            assert login_ok["remaining"] > 0

            # 2. GET_PAPER (40,000 bytes / 16,384 = 3 chunks)
            await _send_msg(writer, "GET_PAPER", {"session": token})
            chunks = [await _read_msg(reader) for _ in range(3)]
            assert [c["i"] for c in chunks] == [0, 1, 2]
            assert all(c["n"] == 3 for c in chunks)

            # 3. SAVE
            await _send_msg(
                writer, "SAVE", {"session": token, "seq": 1, "qid": "q1", "answer": "B"}
            )
            ack = await _read_msg(reader)
            assert ack["type"] == "ACK"
            assert ack["seq"] == 1

            # 4. HEARTBEAT
            await _send_msg(writer, "HEARTBEAT", {"session": token})
            hb = await _read_msg(reader)
            assert hb["type"] == "ACK"
            assert "remaining" in hb

            # 5. Reconnect + RESUME
            writer.close()
            await writer.wait_closed()

            reader2, writer2 = await asyncio.open_connection("127.0.0.1", server.bound_port)
            await _send_msg(writer2, "RESUME", {"session": token, "last_seq": 1})
            res_ok = await _read_msg(reader2)
            assert res_ok["type"] == "RESUME_OK"
            assert res_ok["held"] == [["q1", 1]]

            # 6. SUBMIT
            await _send_msg(writer2, "SUBMIT", {"session": token, "seq": 2})
            sub_ack = await _read_msg(reader2)
            assert sub_ack["type"] == "ACK"
            assert sub_ack["final"] is True
            assert token in store.submitted

            writer2.close()
            await writer2.wait_closed()
        finally:
            await server.stop()

    asyncio.run(_run())


def test_v3_ack_waits_for_group_commit_future() -> None:
    """ACK for SAVE must NOT be sent until store.save() Future completes."""

    async def _run() -> None:
        store = _MockStore(defer_commit=True)
        server = ExamAsyncServer(
            session_mgr=_MockSessionManager(),
            store=store,
            protocol=_MockProtocol,
            config=ServerConfig(host="127.0.0.1", port=0),
        )
        await server.start()
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", server.bound_port)
            await _send_msg(writer, "LOGIN", {"student_id": "s200", "credential": "pw"})
            token = (await _read_msg(reader))["session"]

            await _send_msg(
                writer, "SAVE", {"session": token, "seq": 1, "qid": "q1", "answer": "42"}
            )

            # Give server loop time to enqueue save — must NOT have sent ACK yet
            await asyncio.sleep(0.05)
            assert len(store.pending_futures) == 1
            try:
                await asyncio.wait_for(reader.readexactly(1), timeout=0.05)
                raise AssertionError("Server sent ACK before Future completed!")
            except TimeoutError:
                pass

            # Complete group-commit Future -> ACK arrives
            store.flush_all()
            ack = await _read_msg(reader)
            assert ack["type"] == "ACK"
            assert ack["seq"] == 1

            writer.close()
            await writer.wait_closed()
        finally:
            await server.stop()

    asyncio.run(_run())


def test_v3_pre_login_timeout_evicts_slow_client() -> None:
    """A hold-open client that never logs in is evicted after pre_login_timeout_s."""

    async def _run() -> None:
        limits = AdmissionController(LimitsConfig(pre_login_timeout_s=0.15))
        server = ExamAsyncServer(
            session_mgr=_MockSessionManager(),
            store=_MockStore(),
            protocol=_MockProtocol,
            limits=limits,
            config=ServerConfig(host="127.0.0.1", port=0, pre_login_timeout_s=0.15),
        )
        await server.start()
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", server.bound_port)
            err = await _read_msg(reader)
            assert err["type"] == "ERR"
            assert err["code"] == "PRE_LOGIN_TIMEOUT"
            writer.close()
            await writer.wait_closed()
        finally:
            await server.stop()

    asyncio.run(_run())

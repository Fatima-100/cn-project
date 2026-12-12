"""Task B6: end-to-end correctness suite, run against BOTH V1 (threaded) and V3 (asyncio).

V3 runs in-process (a background event-loop thread) using ExamAsyncServer with B's real
SessionManager and AnswerStore. V1 runs as a subprocess with this CLI contract:

    python server_threaded.py --host 127.0.0.1 --port N --db PATH --paper PATH [--no-nodelay]

(sessions persist in PATH + ".sessions"; answers in PATH).
"""

from __future__ import annotations

import asyncio
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import protocol
from limits import AdmissionController, LimitsConfig
from protocol import FrameDecoder
from server_async import ExamAsyncServer, ServerConfig
from session import SessionManager
from store import AnswerStore

ROOT = Path(__file__).resolve().parent.parent
PAPER = bytes((i * 7) % 251 for i in range(40_000))
HOST = "127.0.0.1"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind((HOST, 0))
        return int(s.getsockname()[1])


def _wait_port(port: int, proc: subprocess.Popen | None = None) -> None:
    deadline = time.time() + 15
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            raise RuntimeError("server process exited early")
        try:
            socket.create_connection((HOST, port), timeout=0.5).close()
            return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("server did not start")


class _V3Runner:
    def __init__(self, workdir: Path) -> None:
        self.db = str(workdir / "exam.db")
        self.port = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._parts: tuple | None = None

    def start(self) -> None:
        self.port = _free_port()
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()

        async def boot() -> tuple:
            store = AnswerStore(self.db)
            sessions = SessionManager(db_path=self.db + ".sessions")
            relaxed = LimitsConfig(
                session_rate_per_sec=10_000,
                session_burst=10_000,
                student_login_rate_per_sec=10_000,
                student_login_burst=10_000,
                ip_login_rate_per_sec=10_000,
                ip_login_burst=10_000,
                max_per_ip_connections=10_000,
            )
            server = ExamAsyncServer(
                session_mgr=sessions,
                store=store,
                protocol=protocol,
                limits=AdmissionController(relaxed),
                config=ServerConfig(host=HOST, port=self.port, paper_bytes=PAPER),
            )
            await server.start()
            return server, store, sessions

        self._parts = asyncio.run_coroutine_threadsafe(boot(), self._loop).result(timeout=15)

    def stop(self) -> None:
        assert self._loop is not None and self._parts is not None
        server, store, sessions = self._parts
        asyncio.run_coroutine_threadsafe(server.stop(), self._loop).result(timeout=15)
        store.close()
        sessions.close()
        self._loop.call_soon_threadsafe(self._loop.stop)
        assert self._thread is not None
        self._thread.join(timeout=10)
        self._loop.close()


class _V1Runner:
    def __init__(self, workdir: Path) -> None:
        self.db = str(workdir / "exam.db")
        self.paper_path = workdir / "paper.bin"
        self.paper_path.write_bytes(PAPER)
        self.port = 0
        self._proc: subprocess.Popen | None = None

    def start(self) -> None:
        self.port = _free_port()
        self._proc = subprocess.Popen(
            [
                sys.executable, "-u", "server_threaded.py",
                "--host", HOST, "--port", str(self.port),
                "--db", self.db, "--paper", str(self.paper_path),
            ],
            cwd=ROOT,
        )
        _wait_port(self.port, self._proc)

    def stop(self) -> None:
        assert self._proc is not None
        self._proc.terminate()
        try:
            self._proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            self._proc.wait(timeout=10)


class Handle:
    def __init__(self, runner) -> None:
        self._runner = runner

    @property
    def port(self) -> int:
        return int(self._runner.port)

    def restart(self) -> None:
        self._runner.stop()
        self._runner.start()


@pytest.fixture(params=["v1_threaded", "v3_async"])
def server(request, tmp_path):
    runner = _V1Runner(tmp_path) if request.param == "v1_threaded" else _V3Runner(tmp_path)
    runner.start()
    yield Handle(runner)
    runner.stop()


class Client:
    def __init__(self, port: int) -> None:
        self.sock = socket.create_connection((HOST, port), timeout=10)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.dec = FrameDecoder()
        self.pending: list[dict] = []

    def send(self, msg_type: str, **fields) -> None:
        self.sock.sendall(protocol.encode(msg_type, fields))

    def recv(self) -> dict:
        while not self.pending:
            data = self.sock.recv(4096)
            if not data:
                raise ConnectionError("server closed the connection")
            self.pending.extend(self.dec.feed(data))
        return self.pending.pop(0)

    def request(self, msg_type: str, **fields) -> dict:
        self.send(msg_type, **fields)
        return self.recv()

    def login(self, student: str = "S0001") -> str:
        reply = self.request("LOGIN", student_id=student, credential="pw")
        assert reply["type"] == "LOGIN_OK", reply
        return reply["session"]

    def close(self) -> None:
        self.sock.close()


@pytest.fixture
def connect(server):
    clients: list[Client] = []

    def _connect() -> Client:
        c = Client(server.port)
        clients.append(c)
        return c

    yield _connect
    for c in clients:
        c.close()


def _held(reply: dict) -> list[list]:
    """Held answers as [[qid, seq], ...] ordered by seq (JSON turns tuples into lists)."""
    return sorted((list(h) for h in reply["held"]), key=lambda h: h[1])


def test_full_lifecycle(connect) -> None:
    c = connect()
    tok = c.login()
    c.send("GET_PAPER", session=tok)
    first = c.recv()
    chunks = [first] + [c.recv() for _ in range(first["n"] - 1)]
    assert protocol.assemble_paper(chunks) == PAPER
    ack = c.request("SAVE", session=tok, seq=1, qid="Q1", answer="B")
    assert ack["type"] == "ACK" and ack["seq"] == 1 and ack["remaining"] > 0
    assert c.request("HEARTBEAT", session=tok)["type"] == "ACK"
    final = c.request("SUBMIT", session=tok, seq=2)
    assert final["type"] == "ACK" and final["final"] is True


def test_partial_writes_byte_by_byte(connect) -> None:
    c = connect()
    frame = protocol.encode("LOGIN", {"student_id": "S7", "credential": "pw"})
    for i in range(len(frame)):
        c.sock.sendall(frame[i : i + 1])
        time.sleep(0.001)
    assert c.recv()["type"] == "LOGIN_OK"


def test_two_frames_in_one_write(connect) -> None:
    c = connect()
    tok = c.login()
    beat = protocol.encode("HEARTBEAT", {"session": tok})
    c.sock.sendall(beat + beat)
    assert c.recv()["type"] == "ACK" and c.recv()["type"] == "ACK"


def test_slow_reader_still_gets_whole_paper(connect) -> None:
    c = connect()
    tok = c.login()
    c.send("GET_PAPER", session=tok)
    dec = FrameDecoder()
    chunks: list[dict] = []
    reads = 0
    while not chunks or len(chunks) < chunks[0]["n"]:
        data = c.sock.recv(512)
        assert data, "server closed before the paper finished"
        chunks.extend(dec.feed(data))
        reads += 1
        if reads % 40 == 0:
            time.sleep(0.01)
    assert protocol.assemble_paper(chunks) == PAPER


def test_duplicate_save_is_idempotent(connect) -> None:
    c = connect()
    tok = c.login()
    a1 = c.request("SAVE", session=tok, seq=1, qid="Q1", answer="A")
    a2 = c.request("SAVE", session=tok, seq=1, qid="Q1", answer="A")
    assert a1["type"] == a2["type"] == "ACK" and a1["seq"] == a2["seq"] == 1
    assert _held(c.request("RESUME", session=tok, last_seq=1)) == [["Q1", 1]]


def test_stale_lower_seq_does_not_overwrite(connect) -> None:
    c = connect()
    tok = c.login()
    c.request("SAVE", session=tok, seq=5, qid="Q1", answer="new")
    assert c.request("SAVE", session=tok, seq=3, qid="Q1", answer="old")["type"] == "ACK"
    assert _held(c.request("RESUME", session=tok, last_seq=5)) == [["Q1", 5]]


def test_duplicate_submit_returns_final_ack_both_times(connect) -> None:
    c = connect()
    tok = c.login()
    c.request("SAVE", session=tok, seq=1, qid="Q1", answer="A")
    s1 = c.request("SUBMIT", session=tok, seq=2)
    s2 = c.request("SUBMIT", session=tok, seq=2)
    assert s1["final"] is True and s2["final"] is True


def test_lost_ack_retry_after_reconnect(connect) -> None:
    c1 = connect()
    tok = c1.login()
    c1.send("SAVE", session=tok, seq=1, qid="Q1", answer="A")
    c1.close()  # the ACK is "lost": the client never reads it
    c2 = connect()
    c2.request("RESUME", session=tok, last_seq=0)
    ack = c2.request("SAVE", session=tok, seq=1, qid="Q1", answer="A")  # retry, same seq
    assert ack["type"] == "ACK" and ack["seq"] == 1
    assert _held(c2.request("RESUME", session=tok, last_seq=1)) == [["Q1", 1]]  # exactly once


def test_resume_returns_everything_acked(connect) -> None:
    c1 = connect()
    tok = c1.login()
    for i in range(1, 6):
        assert c1.request("SAVE", session=tok, seq=i, qid=f"Q{i}", answer="x")["type"] == "ACK"
    c1.close()
    c2 = connect()
    reply = c2.request("RESUME", session=tok, last_seq=5)
    assert reply["type"] == "RESUME_OK" and reply["remaining"] > 0
    assert _held(reply) == [[f"Q{i}", i] for i in range(1, 6)]


def test_server_restart_loses_no_acked_answer(server, connect) -> None:
    c = connect()
    tok = c.login("S42")
    for i in range(1, 11):
        assert c.request("SAVE", session=tok, seq=i, qid=f"Q{i}", answer="x")["type"] == "ACK"
    c.close()
    server.restart()
    c2 = Client(server.port)
    try:
        reply = c2.request("RESUME", session=tok, last_seq=10)
        assert reply["type"] == "RESUME_OK", reply
        assert _held(reply) == [[f"Q{i}", i] for i in range(1, 11)]
    finally:
        c2.close()


def test_timer_never_increases(connect) -> None:
    c = connect()
    tok = c.login()
    values = []
    for _ in range(6):
        values.append(c.request("HEARTBEAT", session=tok)["remaining"])
        time.sleep(0.05)
    assert values == sorted(values, reverse=True)


def test_relogin_does_not_reset_timer(connect) -> None:
    c1 = connect()
    first = c1.request("LOGIN", student_id="S9", credential="pw")
    time.sleep(0.3)
    c2 = connect()
    second = c2.request("LOGIN", student_id="S9", credential="pw")
    assert second["session"] == first["session"]
    assert second["remaining"] < first["remaining"]


def test_oversize_frame_gets_bad_frame_and_close(connect) -> None:
    c = connect()
    c.sock.sendall((protocol.MAX_FRAME_SIZE + 1).to_bytes(4, "big"))
    reply = c.recv()
    assert reply["type"] == "ERR" and reply["code"] == "BAD_FRAME"
    with pytest.raises((ConnectionError, OSError)):
        for _ in range(50):
            c.recv()


def test_garbage_body_gets_bad_frame(connect) -> None:
    c = connect()
    c.sock.sendall((5).to_bytes(4, "big") + b"\xff\xfe\xfd\xfc\xfb")
    assert c.recv()["code"] == "BAD_FRAME"


def test_requests_without_valid_session_are_unauthorized(connect) -> None:
    c = connect()
    reply = c.request("SAVE", session="bogus", seq=1, qid="Q1", answer="A")
    assert reply["type"] == "ERR" and reply["code"] == "UNAUTHORIZED"
    assert c.request("RESUME", session="bogus", last_seq=0)["code"] == "INVALID_SESSION"


def test_unknown_message_type_is_an_error_not_a_crash(connect) -> None:
    c = connect()
    tok = c.login()
    reply = c.request("FROBNICATE", session=tok)
    assert reply["type"] == "ERR" and reply["code"] == "UNKNOWN_TYPE"
    assert c.request("HEARTBEAT", session=tok)["type"] == "ACK"


def test_many_concurrent_clients_zero_lost_answers(server) -> None:
    n_clients, n_answers = 40, 5
    results: dict[int, list[list]] = {}
    errors: list[str] = []

    def worker(i: int) -> None:
        try:
            c = Client(server.port)
            tok = c.login(f"S{i:04d}")
            for q in range(1, n_answers + 1):
                ack = c.request("SAVE", session=tok, seq=q, qid=f"Q{q}", answer=f"a{i}")
                assert ack["type"] == "ACK"
            assert c.request("SUBMIT", session=tok, seq=n_answers + 1)["final"] is True
            results[i] = _held(c.request("RESUME", session=tok, last_seq=6))
            c.close()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"client {i}: {exc!r}")

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n_clients)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not errors, errors[:3]
    assert len(results) == n_clients
    for held in results.values():
        assert held == [[f"Q{q}", q] for q in range(1, n_answers + 1)]
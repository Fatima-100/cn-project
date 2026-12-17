import base64
import random

import pytest

from loadgen import client as module


@pytest.mark.asyncio
@pytest.mark.parametrize("failed_phase", ["RESUME", "REPLAY"])
async def test_failed_recovery_stream_is_discarded_before_retry(monkeypatch, failed_phase):
    opened = []

    class Connection:
        def __init__(self, number):
            self.number = number
            self.closed = False
            self.calls = []

        async def send(self, *args, **kwargs):
            pass

        async def recv(self, *args):
            return {"type": "PAPER_CHUNK", "i": 0, "n": 1,
                    "data": base64.b64encode(b"paper").decode()}

        async def request(self, kind, timeout, **fields):
            assert not self.closed
            self.calls.append(kind)
            if kind == "LOGIN":
                return {"type": "LOGIN_OK", "session": "token", "last_seq": 0}
            if self.number == 0 and kind == "SAVE":
                raise TimeoutError("SAVE committed but its ACK was delayed")
            if self.number == 1:
                if kind == "RESUME":
                    if failed_phase == "RESUME":
                        raise TimeoutError("RESUME_OK is still in flight")
                    return {"type": "RESUME_OK", "held": []}
                if failed_phase == "REPLAY" and kind == "SAVE":
                    raise TimeoutError("Replay ACK is still in flight")
                # This is what an unsafe reuse would read as the next RPC reply.
                return {"type": "RESUME_OK", "held": []}
            if kind == "RESUME":
                return {"type": "RESUME_OK", "held": []}
            return {"type": "ACK", "seq": fields.get("seq", 0), "final": kind == "SUBMIT"}

        def close(self):
            self.closed = True

    async def open_connection(*args):
        connection = Connection(len(opened))
        opened.append(connection)
        return connection

    monkeypatch.setattr(module, "_open", open_connection)
    params = module.ClientParams(exam_s=1, autosave_s=.01, heartbeat_s=.05,
                                 disconnect_prob=0, max_attempts=3,
                                 backoff_base_s=0, backoff_cap_s=0)
    record = await module.run_client("127.0.0.1", 1, "S1", params, random.Random(1))
    assert len(opened) >= 3
    assert opened[1].closed
    assert opened[1].calls == (["RESUME"] if failed_phase == "RESUME" else ["RESUME", "SAVE"])
    assert record.ok, record.errors


@pytest.mark.asyncio
async def test_rejected_login_closes_its_connection(monkeypatch):
    class Connection:
        closed = False

        async def request(self, *args, **kwargs):
            return {"type": "ERR", "code": "AUTH_FAILED"}

        def close(self):
            self.closed = True

    connection = Connection()

    async def open_connection(*args):
        return connection

    monkeypatch.setattr(module, "_open", open_connection)
    record = await module.run_client("127.0.0.1", 1, "S1")
    assert not record.ok
    assert connection.closed

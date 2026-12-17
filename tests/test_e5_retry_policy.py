"""E5 must respect overload hints without creating a reconnect storm."""
import random

import pytest

from experiments import e5_failures as e5


class Link:
    def __init__(self, *outcomes):
        self.outcomes = iter(outcomes)
        self.calls = []
        self.closed = False

    async def request(self, kind, **fields):
        self.calls.append((kind, fields))
        outcome = next(self.outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def abort(self):
        self.closed = True


def student():
    actor = e5.Student(1, 0, {"backoff_base_s": 0.2, "backoff_cap_s": 5}, random.Random(1))
    actor.token = "same-session"
    return actor


@pytest.mark.parametrize("kind", ["SAVE", "SUBMIT"])
async def test_busy_retries_same_connection_and_sequence_after_server_delay(monkeypatch, kind):
    actor = student()
    link = Link({"type": "BUSY", "retry_after_ms": 1000}, {"type": "ACK", "seq": 7})
    delays = []

    async def sleep(seconds):
        delays.append(seconds)

    async def unexpected_reconnect(crash):
        pytest.fail("BUSY did not break the connection")

    monkeypatch.setattr(e5.asyncio, "sleep", sleep)
    monkeypatch.setattr(actor, "connect", unexpected_reconnect)
    result_link, reply = await actor.request_ack(link, {}, kind, 7)
    assert result_link is link and reply["seq"] == 7 and not link.closed
    assert delays == [1.0] and actor.busy_responses == 1
    assert link.calls == [(kind, {"session": "same-session", "seq": 7})] * 2


async def test_operation_backoff_survives_successful_resume_and_keeps_save_sequence(monkeypatch):
    actor = student()
    links = [Link(TimeoutError()), Link(TimeoutError()), Link({"type": "ACK", "seq": 9})]
    replacements = iter(links[1:])
    windows = []
    delays = []

    class UpperJitter:
        def uniform(self, low, high):
            windows.append(high)
            return high

    async def sleep(seconds):
        delays.append(seconds)

    async def resume(crash):
        return next(replacements)

    actor.rng = UpperJitter()
    monkeypatch.setattr(e5.asyncio, "sleep", sleep)
    monkeypatch.setattr(actor, "connect", resume)
    link, reply = await actor.request_ack(links[0], {}, "SAVE", 9, qid="Q9", answer="A")
    assert link is links[2] and reply["seq"] == 9
    assert windows == delays == [0.2, 0.4]
    assert all(item.calls == [("SAVE", {"session": "same-session", "seq": 9,
                                       "qid": "Q9", "answer": "A"})] for item in links)
    assert links[0].closed and links[1].closed


async def test_permanent_rejection_is_not_retried_until_experiment_timeout():
    actor = student()
    link = Link({"type": "ERR", "code": "TIME_UP"})
    with pytest.raises(e5.RecoveryRejected, match="TIME_UP"):
        await actor.request_ack(link, {}, "SAVE", 1)
    assert len(link.calls) == 1

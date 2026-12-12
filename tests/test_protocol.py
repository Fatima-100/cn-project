"""Tests for Task B2: framing, FrameDecoder, and paper chunking (protocol.py)."""

import random
import struct

import pytest

import protocol
from protocol import FrameDecoder, MessageType, ProtocolError


def _frame(body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + body


def test_encode_layout_and_roundtrip() -> None:
    frame = protocol.encode("SAVE", {"session": "s1", "seq": 7, "qid": "Q3", "answer": "B"})
    (length,) = struct.unpack(">I", frame[:4])
    assert length == len(frame) - 4
    msg = protocol.decode(frame[4:])
    assert msg == {"type": "SAVE", "session": "s1", "seq": 7, "qid": "Q3", "answer": "B"}


def test_encode_accepts_enum_and_no_payload() -> None:
    msg = FrameDecoder().feed(protocol.encode(MessageType.HEARTBEAT))
    assert msg == [{"type": "HEARTBEAT"}]


def test_unicode_roundtrip() -> None:
    frame = protocol.encode("SAVE", {"answer": "جواب ✓"})
    assert FrameDecoder().feed(frame)[0]["answer"] == "جواب ✓"


def test_payload_cannot_override_type() -> None:
    with pytest.raises(ProtocolError):
        protocol.encode("SAVE", {"type": "SUBMIT"})


def test_encode_rejects_oversize() -> None:
    with pytest.raises(ProtocolError):
        protocol.encode("SAVE", {"answer": "x" * protocol.MAX_FRAME_SIZE})


def test_exactly_max_size_frame_is_accepted() -> None:
    overhead = len(protocol.encode("SAVE", {"answer": ""})) - 4
    pad = protocol.MAX_FRAME_SIZE - overhead
    frame = protocol.encode("SAVE", {"answer": "x" * pad})
    assert len(frame) - 4 == protocol.MAX_FRAME_SIZE
    assert len(FrameDecoder().feed(frame)) == 1


def _stream() -> tuple[bytes, list[dict]]:
    msgs = [
        ("LOGIN", {"student_id": "S1", "credential": "pw"}),
        ("SAVE", {"session": "t", "seq": 1, "qid": "Q1", "answer": "A" * 300}),
        ("HEARTBEAT", {"session": "t"}),
    ]
    data = b"".join(protocol.encode(t, p) for t, p in msgs)
    expected = [{"type": t, **p} for t, p in msgs]
    return data, expected


def test_split_at_every_byte_boundary() -> None:
    data, expected = _stream()
    for cut in range(len(data) + 1):
        dec = FrameDecoder()
        got = dec.feed(data[:cut]) + dec.feed(data[cut:])
        assert got == expected, f"failed when split at byte {cut}"


def test_one_byte_at_a_time() -> None:
    data, expected = _stream()
    dec = FrameDecoder()
    got: list[dict] = []
    for i in range(len(data)):
        got += dec.feed(data[i : i + 1])
    assert got == expected


def test_many_frames_in_one_read() -> None:
    data, expected = _stream()
    assert FrameDecoder().feed(data * 3) == expected * 3


def test_decoder_rejects_oversize_length_without_waiting_for_body() -> None:
    with pytest.raises(ProtocolError):
        FrameDecoder().feed(struct.pack(">I", protocol.MAX_FRAME_SIZE + 1))


def test_decoder_rejects_zero_length() -> None:
    with pytest.raises(ProtocolError):
        FrameDecoder().feed(struct.pack(">I", 0))


@pytest.mark.parametrize(
    "body",
    [b"\xff\xfe\xfd", b"{not json", b"[1, 2, 3]", b'"text"', b"123", b"null"],
)
def test_decoder_rejects_bad_bodies(body: bytes) -> None:
    with pytest.raises(ProtocolError):
        FrameDecoder().feed(_frame(body))


def test_fuzz_random_bytes_only_raise_protocol_error() -> None:
    rng = random.Random(1234)
    for _ in range(2000):
        blob = bytes(rng.randrange(256) for _ in range(rng.randrange(0, 80)))
        try:
            FrameDecoder().feed(blob)
        except ProtocolError:
            pass


def test_fuzz_random_length_prefixes() -> None:
    rng = random.Random(99)
    for _ in range(500):
        length = rng.randrange(0, 2**32)
        try:
            FrameDecoder().feed(struct.pack(">I", length) + b"{}")
        except ProtocolError:
            pass


def test_paper_chunk_roundtrip() -> None:
    paper = bytes(random.Random(5).randrange(256) for _ in range(200_000))
    chunks = protocol.chunk_paper(paper)
    assert chunks[0]["n"] == len(chunks) == 13
    wire = b"".join(protocol.encode("PAPER_CHUNK", c) for c in chunks)
    received = FrameDecoder().feed(wire)
    assert protocol.assemble_paper(received[::-1]) == paper


def test_paper_chunks_fit_in_one_frame() -> None:
    chunk = protocol.chunk_paper(b"z" * protocol.PAPER_CHUNK_SIZE)[0]
    assert len(protocol.encode("PAPER_CHUNK", chunk)) - 4 <= protocol.MAX_FRAME_SIZE


def test_missing_chunk_detected() -> None:
    chunks = protocol.chunk_paper(b"a" * 50_000)
    with pytest.raises(ProtocolError):
        protocol.assemble_paper(chunks[:-1])
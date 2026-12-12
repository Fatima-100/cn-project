"""Task B2: framing tests (every byte boundary, oversize, malformed, fuzz, paper chunks)."""

import random

import pytest

import protocol
from protocol import FrameDecoder, ProtocolError


def _wire() -> bytes:
    return b"".join(
        protocol.encode("SAVE", {"session": "a" * 32, "seq": i, "qid": "Q1", "answer": "é✓"})
        for i in range(3)
    )


def test_encode_layout_and_roundtrip() -> None:
    frame = protocol.encode("ACK", {"seq": 7, "remaining": 12.5})
    assert int.from_bytes(frame[:4], "big") == len(frame) - 4
    assert protocol.decode(frame[4:]) == {"type": "ACK", "seq": 7, "remaining": 12.5}


def test_payload_may_not_contain_a_type_field() -> None:
    with pytest.raises(ProtocolError):
        protocol.encode("ACK", {"type": "EVIL"})


@pytest.mark.parametrize("cut", range(0, len(_wire()) + 1))
def test_split_at_every_byte_boundary(cut: int) -> None:
    wire = _wire()
    d = FrameDecoder()
    assert len(d.feed(wire[:cut]) + d.feed(wire[cut:])) == 3


def test_one_byte_at_a_time_and_all_in_one() -> None:
    wire = _wire()
    d = FrameDecoder()
    out = []
    for b in wire:
        out += d.feed(bytes([b]))
    assert [m["seq"] for m in out] == [0, 1, 2]
    assert len(FrameDecoder().feed(wire)) == 3


def test_oversize_rejected_from_header_alone() -> None:
    with pytest.raises(ProtocolError):
        FrameDecoder().feed((protocol.MAX_FRAME_SIZE + 1).to_bytes(4, "big"))


def test_max_size_frame_is_accepted_but_one_more_byte_is_not() -> None:
    d = FrameDecoder()
    assert d.feed((protocol.MAX_FRAME_SIZE).to_bytes(4, "big")) == []  # waits for the body
    with pytest.raises(ProtocolError):
        protocol.encode("SAVE", {"answer": "x" * protocol.MAX_FRAME_SIZE})


@pytest.mark.parametrize(
    "bad",
    [
        b"\x00\x00\x00\x00",                              # length 0
        (2).to_bytes(4, "big") + b"[]",                   # not an object
        (3).to_bytes(4, "big") + b"\xff\xfe\xfd",         # not UTF-8
        (4).to_bytes(4, "big") + b"{bad",                 # not JSON
    ],
)
def test_malformed_frames_raise(bad: bytes) -> None:
    with pytest.raises(ProtocolError):
        FrameDecoder().feed(bad)


def test_fuzz_random_bytes_only_raises_protocol_error() -> None:
    rng = random.Random(1)
    for _ in range(2000):
        try:
            FrameDecoder().feed(rng.randbytes(rng.randint(0, 60)))
        except ProtocolError:
            pass


def test_paper_chunking_roundtrip_and_order_independence() -> None:
    paper = bytes(range(256)) * 300
    chunks = protocol.chunk_paper(paper)
    assert len(chunks) == -(-len(paper) // protocol.PAPER_CHUNK_SIZE)
    assert protocol.assemble_paper(list(reversed(chunks))) == paper
    assert protocol.assemble_paper(protocol.chunk_paper(b"")) == b""
    for c in chunks:  # every chunk fits in one frame
        assert len(protocol.encode("PAPER_CHUNK", c)) <= protocol.MAX_FRAME_SIZE + 4


def test_incomplete_paper_is_rejected() -> None:
    chunks = protocol.chunk_paper(bytes(100_000))
    with pytest.raises(ProtocolError):
        protocol.assemble_paper(chunks[:-1])
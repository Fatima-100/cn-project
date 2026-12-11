"""Length-prefixed JSON framing and message codecs (Owner: Member B, Task B2).

Shared contract (Task Book §3):
- 4-byte big-endian unsigned length prefix + UTF-8 JSON body.
- Max frame size: 64 KB (65,536 bytes).
- Question paper transferred in chunked frames (default 16 KB per chunk).
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

HEADER_SIZE = 4
MAX_FRAME_SIZE = 64 * 1024
PAPER_CHUNK_SIZE = 16 * 1024


class MessageType(StrEnum):
    LOGIN = "LOGIN"
    LOGIN_OK = "LOGIN_OK"
    GET_PAPER = "GET_PAPER"
    PAPER_CHUNK = "PAPER_CHUNK"
    SAVE = "SAVE"
    HEARTBEAT = "HEARTBEAT"
    SUBMIT = "SUBMIT"
    RESUME = "RESUME"
    RESUME_OK = "RESUME_OK"
    ACK = "ACK"
    BUSY = "BUSY"
    ERR = "ERR"


class ProtocolError(Exception):
    """Raised on malformed or oversize frames."""


def encode(msg_type: str | MessageType, payload: dict[str, Any] | None = None) -> bytes:
    """Encode a message dict into a 4-byte big-endian length-prefixed UTF-8 JSON frame."""
    raise NotImplementedError("Implemented by Member B (Task B2)")


def decode(frame: bytes) -> dict[str, Any]:
    """Decode a single JSON frame body (without the 4-byte length header)."""
    raise NotImplementedError("Implemented by Member B (Task B2)")


class FrameDecoder:
    """Incremental decoder handling arbitrary partial reads/writes."""

    def __init__(self, max_frame_size: int = MAX_FRAME_SIZE) -> None:
        self.max_frame_size = max_frame_size

    def feed(self, data: bytes) -> list[dict[str, Any]]:
        """Feed incoming bytes and return zero or more decoded messages."""
        raise NotImplementedError("Implemented by Member B (Task B2)")

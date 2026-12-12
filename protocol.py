"""Length-prefixed JSON framing and message codecs (Owner: Member B, Task B2).

Shared contract (Task Book §3):
- 4-byte big-endian unsigned length prefix + UTF-8 JSON body.
- Max frame size: 64 KB (65,536 bytes).
- Question paper transferred in chunked frames (default 16 KB per chunk).
- The JSON body is flat: a "type" field plus the message fields (see docs/protocol.md).
"""

from __future__ import annotations

import base64
import json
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
    message: dict[str, Any] = dict(payload or {})
    message["type"] = str(msg_type)  # the message type always wins over a stray payload key
    try:
        body = json.dumps(message, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ProtocolError(f"message is not JSON serialisable: {exc}") from exc
    if len(body) > MAX_FRAME_SIZE:
        raise ProtocolError(f"frame body of {len(body)} bytes exceeds {MAX_FRAME_SIZE}")
    return len(body).to_bytes(HEADER_SIZE, "big") + body


def decode(frame: bytes) -> dict[str, Any]:
    """Decode a single JSON frame body (without the 4-byte length header)."""
    try:
        message = json.loads(bytes(frame).decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:  # JSONDecodeError is a ValueError
        raise ProtocolError(f"invalid frame body: {exc}") from exc
    if not isinstance(message, dict):
        raise ProtocolError("frame body must be a JSON object")
    return message


class FrameDecoder:
    """Incremental decoder handling arbitrary partial reads/writes.

    TCP is a byte stream: one ``recv`` may hold half a frame, exactly one frame, or several
    frames. Bytes are buffered until a whole frame is present. The length header is checked
    as soon as its 4 bytes arrive, so an oversize frame is rejected without waiting for (or
    storing) its body. After a ProtocolError the caller is expected to close the connection.
    """

    def __init__(self, max_frame_size: int = MAX_FRAME_SIZE) -> None:
        self.max_frame_size = max_frame_size
        self._buf = bytearray()

    def feed(self, data: bytes) -> list[dict[str, Any]]:
        """Feed incoming bytes and return zero or more decoded messages."""
        self._buf += data
        messages: list[dict[str, Any]] = []
        while len(self._buf) >= HEADER_SIZE:
            length = int.from_bytes(self._buf[:HEADER_SIZE], "big")
            if length == 0:
                raise ProtocolError("empty frame (length 0)")
            if length > self.max_frame_size:
                raise ProtocolError(f"frame length {length} exceeds {self.max_frame_size}")
            end = HEADER_SIZE + length
            if len(self._buf) < end:
                break  # body not complete yet: wait for more bytes
            body = bytes(self._buf[HEADER_SIZE:end])
            del self._buf[:end]
            messages.append(decode(body))
        return messages


def chunk_paper(paper: bytes, chunk_size: int = PAPER_CHUNK_SIZE) -> list[dict[str, Any]]:
    """Split the paper into PAPER_CHUNK payloads ``{i, n, data}`` (data is base64 text)."""
    total = max(1, -(-len(paper) // chunk_size))  # ceil; an empty paper is one empty chunk
    return [
        {
            "i": i,
            "n": total,
            "data": base64.b64encode(paper[i * chunk_size : (i + 1) * chunk_size]).decode("ascii"),
        }
        for i in range(total)
    ]


def assemble_paper(chunks: list[dict[str, Any]]) -> bytes:
    """Rebuild the paper from PAPER_CHUNK messages (any arrival order, all chunks required)."""
    if not chunks:
        raise ProtocolError("no paper chunks")
    total = int(chunks[0]["n"])
    by_index = {int(c["i"]): c for c in chunks}
    if len(by_index) != total or set(by_index) != set(range(total)):
        raise ProtocolError(f"incomplete paper: got {len(by_index)} of {total} chunks")
    return b"".join(base64.b64decode(by_index[i]["data"]) for i in range(total))
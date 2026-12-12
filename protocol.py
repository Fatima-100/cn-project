"""Length-prefixed JSON framing and message codecs (Owner: Member B, Task B2).

Shared contract (Task Book §3):
- 4-byte big-endian unsigned length prefix + UTF-8 JSON body.
- Max frame size: 64 KB (65,536 bytes).
- Question paper transferred in chunked frames (default 16 KB per chunk).
- The JSON body is flat: {"type": <MessageType>, <field>: <value>, ...}.
"""

from __future__ import annotations

import base64
import json
import struct
from enum import StrEnum
from typing import Any

HEADER_SIZE = 4
MAX_FRAME_SIZE = 64 * 1024
PAPER_CHUNK_SIZE = 16 * 1024

_HEADER = struct.Struct(">I")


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
    body: dict[str, Any] = {"type": str(msg_type)}
    if payload:
        if "type" in payload:
            raise ProtocolError("payload must not contain a 'type' field")
        body.update(payload)
    try:
        raw = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ProtocolError(f"cannot encode message: {exc}") from exc
    if len(raw) > MAX_FRAME_SIZE:
        raise ProtocolError(f"frame body {len(raw)} bytes exceeds {MAX_FRAME_SIZE}")
    return _HEADER.pack(len(raw)) + raw


def decode(frame: bytes) -> dict[str, Any]:
    """Decode a single JSON frame body (without the 4-byte length header)."""
    try:
        obj = json.loads(frame.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ProtocolError(f"invalid frame body: {exc}") from exc
    if not isinstance(obj, dict):
        raise ProtocolError("frame body must be a JSON object")
    return obj


class FrameDecoder:
    """Incremental decoder handling arbitrary partial reads/writes."""

    def __init__(self, max_frame_size: int = MAX_FRAME_SIZE) -> None:
        self.max_frame_size = max_frame_size
        self._buf = bytearray()

    def feed(self, data: bytes) -> list[dict[str, Any]]:
        """Feed incoming bytes and return zero or more decoded messages."""
        self._buf.extend(data)
        messages: list[dict[str, Any]] = []
        pos = 0
        while True:
            if len(self._buf) - pos < HEADER_SIZE:
                break
            (length,) = _HEADER.unpack_from(self._buf, pos)
            if length == 0:
                raise ProtocolError("zero-length frame")
            if length > self.max_frame_size:
                raise ProtocolError(f"frame length {length} exceeds {self.max_frame_size}")
            end = pos + HEADER_SIZE + length
            if len(self._buf) < end:
                break
            body = bytes(self._buf[pos + HEADER_SIZE : end])
            messages.append(decode(body))
            pos = end
        if pos:
            del self._buf[:pos]
        return messages


def chunk_paper(paper: bytes, chunk_size: int = PAPER_CHUNK_SIZE) -> list[dict[str, Any]]:
    """Split a question paper into PAPER_CHUNK payloads {i, n, data(base64)}."""
    total = max(1, (len(paper) + chunk_size - 1) // chunk_size)
    return [
        {
            "i": idx,
            "n": total,
            "data": base64.b64encode(paper[idx * chunk_size : (idx + 1) * chunk_size]).decode(
                "ascii"
            ),
        }
        for idx in range(total)
    ]


def assemble_paper(chunks: list[dict[str, Any]]) -> bytes:
    """Rebuild the paper from PAPER_CHUNK messages (any arrival order)."""
    if not chunks:
        raise ProtocolError("no chunks")
    total = chunks[0]["n"]
    by_index = {c["i"]: c for c in chunks}
    if len(by_index) != total or set(by_index) != set(range(total)):
        raise ProtocolError("missing or duplicate paper chunks")
    return b"".join(base64.b64decode(by_index[i]["data"]) for i in range(total))
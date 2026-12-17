"""Bounded application-abuse worker, only inside the preflight-checked Docker lab."""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import protocol  # noqa: E402


async def requests(port: int, duration: float) -> dict:
    reader, writer = await asyncio.wait_for(
        asyncio.open_connection("10.10.40.20", port), timeout=5
    )
    decoder = protocol.FrameDecoder()
    pending = []

    async def receive() -> dict:
        while not pending:
            data = await asyncio.wait_for(reader.read(4096), timeout=5)
            if not data:
                raise EOFError("bounded abuse peer closed")
            pending.extend(decoder.feed(data))
        return pending.pop(0)

    counts: dict[str, int] = {}
    transmitted = 0
    try:
        writer.write(protocol.encode("LOGIN", {
            "student_id": "isolated-abuse", "credential": "pw",
        }))
        await writer.drain()
        login = await receive()
        if login.get("type") != "LOGIN_OK":
            return {"login_rejected": True, "reply": login}
        frame = protocol.encode("HEARTBEAT", {"session": login["session"]})
        started = time.monotonic()
        # Fixed private endpoint, at most 2000 messages: 20-message batches at
        # 100-ms intervals exercise the 100/s bucket without an unbounded stream.
        for batch in range(100):
            await asyncio.sleep(max(0.0, started + batch * 0.1 - time.monotonic()))
            if time.monotonic() - started >= duration:
                break
            writer.write(frame * 20)
            await writer.drain()
            transmitted += 20
            for _ in range(20):
                reply = await receive()
                kind = reply.get("type", "missing")
                counts[kind] = counts.get(kind, 0) + 1
        return {
            "replies_by_type": counts, "requests_sent": transmitted,
            "elapsed_s": time.monotonic() - started, "duration_bound_s": duration,
            "scheduled_rate_per_s": 200, "message_bound": 2000,
        }
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass




def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9010)
    ap.add_argument("--duration", type=float, default=12)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    subprocess.run(["bash", "labnet/preflight_isolation.sh"], check=True)
    if not 1 <= args.duration <= 30:
        raise SystemExit("Bounded lab duration must be between 1 and 30 seconds")
    data = asyncio.run(requests(args.port, args.duration))
    Path(args.out).write_text(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()

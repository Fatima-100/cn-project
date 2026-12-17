"""Task C9 (Experiment E8): TCP tuning — socket buffers, flow control, & congestion control.

Transport items 6 & 7:
- Item 6 (Socket buffers / flow control): downloads the ~200 KB chunked question paper
  with a normal reader vs a slow reader with small SO_RCVBUF, capturing download duration
  and Linux `ss -ti` receive-window / buffer telemetry.
- Item 7 (Congestion control & loss): runs paper download over the `mobile` tc netem
  profile (2 Mbit, 60 ms +/- 20 ms, 2% loss) and captures `ss -ti` (`cwnd`, `rtt`,
  `retrans`, `cubic`/`bbr`) evidence.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import random
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import protocol  # noqa: E402


def capture_ss_ti(port: int = 9000) -> str:
    try:
        return subprocess.check_output(
            ["ss", "-tim", f"dport = :{port} or sport = :{port}"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
    except (FileNotFoundError, subprocess.SubprocessError):
        return ""


async def download_paper(
    host: str,
    port: int,
    *,
    rcvbuf: int | None = None,
    slow_delay_ms: float = 0.0,
) -> dict[str, Any]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    writer = None
    try:
        if rcvbuf is not None:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, rcvbuf)
        actual_rcvbuf = sock.getsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF)
        sock.setblocking(False)
        await asyncio.wait_for(
            asyncio.get_running_loop().sock_connect(sock, (host, port)), timeout=10
        )
        reader, writer = await asyncio.open_connection(sock=sock)
        dec = protocol.FrameDecoder()

        async def send_frame(mtype: str, payload: dict[str, Any]) -> None:
            writer.write(protocol.encode(mtype, payload))
            await writer.drain()

        await send_frame("LOGIN", {"student_id": f"e8-{uuid.uuid4().hex}", "credential": "pw"})
        token = None
        while token is None:
            data = await asyncio.wait_for(reader.read(4096), timeout=10)
            if not data:
                raise EOFError("EOF during LOGIN")
            for message in dec.feed(data):
                if message.get("type") == "LOGIN_OK":
                    token = message.get("session")
                    if not isinstance(token, str) or not token:
                        raise ValueError("LOGIN_OK requires a nonempty session token")
                elif message.get("type") in ("ERR", "BUSY"):
                    raise RuntimeError(f"LOGIN rejected: {message}")

        started = time.perf_counter()
        await send_frame("GET_PAPER", {"session": token})
        indices: set[int] = set()
        total_chunks = None
        wire_bytes, paper_bytes = 0, 0
        while total_chunks is None or len(indices) < total_chunks:
            data = await asyncio.wait_for(reader.read(4096), timeout=15)
            if not data:
                raise EOFError("Truncated paper download before all chunks received")
            wire_bytes += len(data)
            if slow_delay_ms > 0:
                await asyncio.sleep(slow_delay_ms / 1000)
            for message in dec.feed(data):
                if message.get("type") == "PAPER_CHUNK":
                    try:
                        index, count = message["i"], message["n"]
                        if any(isinstance(v, bool) or not isinstance(v, int)
                               for v in (index, count)):
                            raise ValueError("Chunk indices/counts must be integers")
                        if count <= 0 or not 0 <= index < count or index in indices:
                            raise ValueError(f"Invalid or duplicate chunk index {index}/{count}")
                        if total_chunks is not None and count != total_chunks:
                            raise ValueError("Paper chunk count changed during transfer")
                        decoded = base64.b64decode(message["data"], validate=True)
                    except (KeyError, TypeError) as exc:
                        raise ValueError("Invalid paper chunk fields") from exc
                    paper_bytes += len(decoded)
                    indices.add(index)
                    total_chunks = count
                elif message.get("type") in ("ERR", "BUSY"):
                    raise RuntimeError(f"Paper download error: {message}")

        elapsed = max(time.perf_counter() - started, 1e-9)
        # Keep diagnostic subprocess latency outside the timed transfer. Sender
        # snapshots during transfer come from the independent server sampler.
        ss_sample = await asyncio.to_thread(capture_ss_ti, port)
        try:
            final_rcvbuf = sock.getsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF)
        except OSError:
            final_rcvbuf = None
        return {
            "requested_rcvbuf": rcvbuf, "actual_rcvbuf": actual_rcvbuf,
            "final_rcvbuf": final_rcvbuf, "slow_delay_ms": slow_delay_ms,
            "chunks_received": len(indices), "bytes_received": wire_bytes,
            "paper_bytes_received": paper_bytes, "download_ms": round(elapsed * 1000, 2),
            "throughput_kbps": round(wire_bytes * 8 / elapsed / 1000, 1),
            "paper_goodput_kbps": round(paper_bytes * 8 / elapsed / 1000, 1),
            "ss_sample_phase": "after_download",
            "ss_ti_sample": ss_sample[:1600],
        }
    finally:
        if writer is None:
            sock.close()
        else:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass




def main() -> None:
    p = argparse.ArgumentParser(description="E8: TCP buffers, flow control & congestion control")
    p.add_argument("--host", default="10.10.40.10")
    p.add_argument("--port", type=int, default=9000)
    p.add_argument("--label", default="normal")
    p.add_argument("--rcvbuf", type=int, default=None)
    p.add_argument("--slow-delay-ms", type=float, default=0.0)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--clients", type=int, default=1)
    p.add_argument("--out", default=None)
    a = p.parse_args()

    if not 1 <= a.clients <= 2000:
        p.error("clients must be between 1 and 2000")

    async def cohort() -> dict:
        rng = random.Random(a.seed)

        async def one(delay: float) -> dict:
            await asyncio.sleep(delay)
            try:
                value = await download_paper(a.host, a.port, rcvbuf=a.rcvbuf,
                                             slow_delay_ms=a.slow_delay_ms)
                return {"ok": True, **value}
            except (OSError, EOFError, TimeoutError, ValueError, RuntimeError) as exc:
                return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

        start = time.monotonic()
        rows = await asyncio.gather(*(one(rng.uniform(0, 1)) for _ in range(a.clients)))
        elapsed = time.monotonic() - start
        good = [r for r in rows if r["ok"]]
        throughput = [r.get("paper_goodput_kbps", r.get("throughput_kbps", 0.0)) for r in rows]
        total = sum(throughput)
        squares = sum(t * t for t in throughput)
        return {
            "n_clients": a.clients, "completed": len(good), "failed": a.clients - len(good),
            "downloads": rows, "wall_s": elapsed,
            "bytes_received": sum(r["bytes_received"] for r in good),
            "download_ms": sum(r["download_ms"] for r in good) / len(good) if good else None,
            "jain_goodput": total * total / (len(rows) * squares) if squares else 0.0,
        }

    res = asyncio.run(cohort())
    res["label"] = a.label
    res["seed"] = a.seed
    out_dir = Path(a.out) if a.out else Path("results") / "E8_tcp_tuning" / a.label / str(a.seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "summary.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(
        f"[E8] label={a.label} bytes={res['bytes_received']} "
        f"download_ms={res['download_ms']} completed={res['completed']}/{a.clients}"
    )


if __name__ == "__main__":
    main()

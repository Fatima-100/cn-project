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
import json
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import protocol  # noqa: E402


def capture_ss_ti(port: int = 9000) -> str:
    try:
        return subprocess.check_output(
            ["ss", "-ti", f"dport = :{port} or sport = :{port}"],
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
    sock = socket.create_connection((host, port), timeout=10)
    if rcvbuf is not None:
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, rcvbuf)
        except OSError:
            pass
    actual_rcvbuf = sock.getsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF)
    sock.setblocking(False)
    reader, writer = await asyncio.open_connection(sock=sock)
    dec = protocol.FrameDecoder()

    async def send_frame(mtype: str, payload: dict[str, Any]) -> None:
        writer.write(protocol.encode(mtype, payload))
        await writer.drain()

    await send_frame("LOGIN", {"student_id": f"e8-{int(time.time() * 1000)}", "credential": "pw"})
    tok = ""
    while not tok:
        data = await asyncio.wait_for(reader.read(4096), timeout=10.0)
        if not data:
            raise EOFError("EOF during LOGIN")
        for m in dec.feed(data):
            if m.get("type") == "LOGIN_OK":
                tok = m["session"]
            elif m.get("type") in ("ERR", "BUSY"):
                raise RuntimeError(f"LOGIN rejected: {m}")

    t0 = time.perf_counter()
    await send_frame("GET_PAPER", {"session": tok})
    seen_indices: set[int] = set()
    total_chunks: int | None = None
    total_bytes = 0
    ss_sample = ""

    while total_chunks is None or len(seen_indices) < total_chunks:
        chunk_data = await asyncio.wait_for(reader.read(4096), timeout=15.0)
        if not chunk_data:
            raise EOFError("Truncated paper download before all chunks received")
        total_bytes += len(chunk_data)
        if slow_delay_ms > 0:
            await asyncio.sleep(slow_delay_ms / 1000.0)
        if len(seen_indices) == 1 and not ss_sample:
            ss_sample = capture_ss_ti(port)
        for m in dec.feed(chunk_data):
            if m.get("type") == "PAPER_CHUNK":
                idx, n_val = int(m["i"]), int(m["n"])
                if n_val <= 0 or idx < 0 or idx >= n_val or idx in seen_indices:
                    raise ValueError(f"Invalid or duplicate chunk index {idx}/{n_val}")
                seen_indices.add(idx)
                total_chunks = n_val
            elif m.get("type") in ("ERR", "BUSY"):
                raise RuntimeError(f"Paper download error: {m}")

    chunks = len(seen_indices)

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    if not ss_sample:
        ss_sample = capture_ss_ti(port)
    writer.close()
    try:
        await writer.wait_closed()
    except OSError:
        pass

    return {
        "requested_rcvbuf": rcvbuf,
        "actual_rcvbuf": actual_rcvbuf,
        "slow_delay_ms": slow_delay_ms,
        "chunks_received": chunks,
        "bytes_received": total_bytes,
        "download_ms": elapsed_ms,
        "throughput_kbps": round((total_bytes * 8.0) / max(1.0, elapsed_ms), 1),
        "ss_ti_sample": ss_sample[:1200],
    }


def main() -> None:
    p = argparse.ArgumentParser(description="E8: TCP buffers, flow control & congestion control")
    p.add_argument("--host", default="10.10.40.10")
    p.add_argument("--port", type=int, default=9000)
    p.add_argument("--label", default="normal")
    p.add_argument("--rcvbuf", type=int, default=None)
    p.add_argument("--slow-delay-ms", type=float, default=0.0)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--out", default=None)
    a = p.parse_args()

    res = asyncio.run(
        download_paper(a.host, a.port, rcvbuf=a.rcvbuf, slow_delay_ms=a.slow_delay_ms)
    )
    res["label"] = a.label
    res["seed"] = a.seed
    out_dir = Path(a.out) if a.out else Path("results") / "E8_tcp_tuning" / a.label / str(a.seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "summary.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(
        f"[E8] label={a.label} bytes={res['bytes_received']} "
        f"download_ms={res['download_ms']} kbps={res['throughput_kbps']}"
    )


if __name__ == "__main__":
    main()

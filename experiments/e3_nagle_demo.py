"""Task B8 (item 5): Nagle / delayed-ACK demonstration against a running server.

The client sends each request as TWO writes (4-byte header, then body) and then waits for
the reply: the classic write-write-read pattern. With Nagle's algorithm ON the body is held
back until the header is ACKed, and the server delays that ACK because it has nothing to
send yet, so each request stalls for the delayed-ACK timer. With TCP_NODELAY the body goes
out at once.

Usage (server must already be running; use Linux or WSL2 so tcpdump can capture 'lo'):
    python experiments/e3_nagle_demo.py --port 9100 --mode both --n 100
    python experiments/e3_nagle_demo.py --port 9100 --mode off     # one run per pcap

Output: a table on screen and results/E3_nagle_demo/<mode>/<seed>/results.json
"""

from __future__ import annotations

import argparse
import json
import platform
import socket
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import protocol  # noqa: E402


def run(host: str, port: int, nodelay: bool, n: int, seed: int) -> dict:
    sock = socket.create_connection((host, port), timeout=10)
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1 if nodelay else 0)
    dec = protocol.FrameDecoder()

    def request(msg_type: str, **fields) -> dict:
        frame = protocol.encode(msg_type, fields)
        sock.sendall(frame[:4])  # write 1: length header
        sock.sendall(frame[4:])  # write 2: body (held by Nagle until write 1 is ACKed)
        while True:
            msgs = dec.feed(sock.recv(4096))
            if msgs:
                return msgs[0]

    student = f"NAGLE-{'on' if nodelay else 'off'}-{seed}-{int(time.time())}"
    token = request("LOGIN", student_id=student, credential="pw")["session"]
    lat_ms = []
    for _ in range(n):
        t0 = time.perf_counter()
        request("HEARTBEAT", session=token)
        lat_ms.append((time.perf_counter() - t0) * 1000)
    sock.close()
    s = sorted(lat_ms)
    return {
        "nodelay": nodelay, "n": n, "seed": seed,
        "mean_ms": round(statistics.fmean(s), 3), "p50_ms": round(s[len(s) // 2], 3),
        "p95_ms": round(s[int(len(s) * 0.95)], 3), "max_ms": round(s[-1], 3),
        "platform": platform.platform(),
    }


def main() -> None:
    p = argparse.ArgumentParser(description="Nagle / delayed-ACK demonstration")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=9100)
    p.add_argument("--n", type=int, default=100, help="requests per run")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--mode", choices=["on", "off", "both"], default="both",
                   help="on = TCP_NODELAY enabled, off = Nagle active")
    p.add_argument("--out", default="results")
    a = p.parse_args()
    settings = {"on": [True], "off": [False], "both": [True, False]}[a.mode]
    print("| TCP_NODELAY | n | mean ms | p50 ms | p95 ms | max ms |")
    print("|---|---|---|---|---|---|")
    for nodelay in settings:
        r = run(a.host, a.port, nodelay, a.n, a.seed)
        label = "nodelay_on" if nodelay else "nodelay_off"
        out = Path(a.out) / "E3_nagle_demo" / label / str(a.seed)
        out.mkdir(parents=True, exist_ok=True)
        (out / "results.json").write_text(json.dumps(r, indent=2), encoding="utf-8")
        print(f"| {'on' if nodelay else 'off'} | {r['n']} | {r['mean_ms']} | {r['p50_ms']} | "
              f"{r['p95_ms']} | {r['max_ms']} |")


if __name__ == "__main__":
    main()
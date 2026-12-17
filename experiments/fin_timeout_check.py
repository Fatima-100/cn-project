"""Observe active-client TIME_WAIT with tcp_fin_timeout=5 in a fresh isolated namespace."""

from __future__ import annotations

import argparse
import json
import platform
import socket
import subprocess
import threading
import time
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    subprocess.run(["bash", "labnet/preflight_isolation.sh"], check=True)
    with socket.create_server(("127.0.0.1", 0)) as listener:
        port = listener.getsockname()[1]
        errors = []

        def server():
            try:
                for _ in range(30):
                    conn, _ = listener.accept()
                    with conn:
                        conn.sendall(b"ready")
                        # Client receives the data and closes first.
                        while conn.recv(32):
                            pass
            except OSError as exc:
                errors.append(str(exc))

        worker = threading.Thread(target=server)
        worker.start()
        for _ in range(30):
            with socket.create_connection(("127.0.0.1", port), timeout=3) as client:
                assert client.recv(32) == b"ready"
        worker.join(timeout=5)
        if worker.is_alive() or errors:
            raise RuntimeError(f"TIME_WAIT workload did not complete: {errors}")

    def snapshot():
        raw = subprocess.check_output(
            ["ss", "-H", "-tan", "state", "time-wait", f"dport = :{port}"], text=True
        )
        return {"count": len(raw.splitlines()), "ss": raw}

    time.sleep(1)
    early = snapshot()
    time.sleep(10)
    late = snapshot()
    result = {
        "kernel": platform.platform(), "active_closer": "client", "connections": 30,
        "tcp_fin_timeout": Path("/proc/sys/net/ipv4/tcp_fin_timeout").read_text().strip(),
        "at_1s": early, "at_11s": late,
        "routes": subprocess.check_output(["ip", "route"], text=True),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2))
    print(json.dumps({k: v for k, v in result.items() if k not in {"at_1s", "at_11s"}}))


if __name__ == "__main__":
    main()

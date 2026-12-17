"""Docker exec worker: run-specific server, PID readiness and bounded clean stop."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from experiments.evidence import write_json_atomic  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    args = ap.parse_args()
    spec_path = Path(args.spec)
    spec = json.loads(spec_path.read_text())
    folder = spec_path.parent
    with (folder / "server.log").open("w", encoding="utf-8") as log:
        proc = subprocess.Popen(
            [sys.executable, *spec["argv"]],
            stdout=log,
            stderr=log,
            env={**os.environ, "METRICS_DIR": str(folder / "metrics")},
        )
        try:
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError("Server exited before readiness; see server.log")
                try:
                    with socket.create_connection(("127.0.0.1", spec["port"]), timeout=0.2):
                        break
                except OSError:
                    time.sleep(0.1)
            else:
                raise TimeoutError("Server readiness exceeded 45 seconds")
            write_json_atomic(folder / "ready.json", {"pid": proc.pid})
            while not (folder / "stop").exists() and proc.poll() is None:
                time.sleep(0.1)
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGTERM)
                try:
                    proc.wait(timeout=45)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            if spec.get("persist_db"):
                database = Path(spec["persist_db"])
                for suffix in ("", ".sessions", "-wal", "-shm", ".sessions-wal", ".sessions-shm"):
                    source = Path(str(database) + suffix)
                    if source.is_file():
                        shutil.copy2(source, folder / ("exam.db" + suffix))
            write_json_atomic(folder / "stopped.json", {"returncode": proc.returncode})


if __name__ == "__main__":
    main()

"""Task B9 (Experiment E5): failures and recovery.

Scenarios, all in one run:
  1. ~5% of clients drop their connection mid-exam (right after sending a SAVE, so the
     ACK is "lost"), then reconnect with RESUME and retry the same seq.
  2. The SERVER is killed hard (kill -9 style) mid-exam and restarted on the same database.
     Every client reconnects with exponential backoff + full jitter (a reconnection storm).
  3. After everything settles, EVERY client re-checks the server: each answer the client saw
     ACKed must still be held (lost = 0) and no answer may appear twice (duplicated = 0).

Usage (starts and kills the server itself):
    python experiments/e5_failures.py --seed 1
    python experiments/e5_failures.py --n-clients 2000 --seed 1 --out results

The server command comes from the config (server_cmd). Placeholders: {python} {port} {db}.
Output: results/E5_failures/<label>/<seed>/{results.json,config.yaml,env.txt}
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import random
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import protocol  # noqa: E402
from protocol import FrameDecoder  # noqa: E402

DEFAULT_CONFIG = "experiments/configs/e5_failures.yaml"
NET_ERRORS = (OSError, ConnectionError, TimeoutError, protocol.ProtocolError)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class ServerProc:
    """Runs the server as a subprocess so it can be killed hard and restarted."""

    def __init__(self, cmd_template: str, db: str, port: int) -> None:
        self.argv = [
            tok.format(python=sys.executable, port=port, db=db) for tok in cmd_template.split()
        ]
        self.port = port
        self.proc: subprocess.Popen[bytes] | None = None

    def start(self) -> None:
        self.proc = subprocess.Popen(self.argv, cwd=ROOT)
        deadline = time.time() + 20
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"server exited early: {self.argv}")
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=0.3).close()
                return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("server did not start in time")

    def kill(self) -> None:
        """Hard kill: no cleanup, no flush (the 'kill -9' of this experiment)."""
        assert self.proc is not None
        self.proc.kill()
        self.proc.wait(timeout=10)

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(timeout=10)


class Link:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader, self.writer = reader, writer
        self.dec = FrameDecoder()
        self.pending: list[dict[str, Any]] = []

    @classmethod
    async def open(cls, port: int) -> Link:
        reader, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), 5)
        return cls(reader, writer)

    async def request(self, msg_type: str, **fields: Any) -> dict[str, Any]:
        self.writer.write(protocol.encode(msg_type, fields))
        await asyncio.wait_for(self.writer.drain(), 5)
        while not self.pending:
            data = await asyncio.wait_for(self.reader.read(4096), 5)
            if not data:
                raise ConnectionError("server closed the connection")
            self.pending.extend(self.dec.feed(data))
        return self.pending.pop(0)

    def abort(self) -> None:
        self.writer.close()


class Student:
    def __init__(self, idx: int, port: int, cfg: dict[str, Any], rng: random.Random) -> None:
        self.idx, self.port, self.cfg, self.rng = idx, port, cfg, rng
        self.token: str | None = None
        self.acked: dict[str, int] = {}
        self.submitted = False
        self.reconnects = 0
        self.lost_seen = 0
        self.dup_seen = 0
        self.recovered_after: float | None = None

    def _check_held(self, held: list[Any]) -> None:
        qids = [h[0] for h in held]
        self.dup_seen += len(qids) - len(set(qids))
        held_map = {h[0]: h[1] for h in held}
        for qid, seq in self.acked.items():
            if held_map.get(qid, 0) < seq:
                self.lost_seen += 1

    async def connect(self, crash: dict[str, Any]) -> Link:
        """Connect (retrying with exponential backoff + full jitter), log in, then RESUME."""
        base, cap = float(self.cfg["backoff_base_s"]), float(self.cfg["backoff_cap_s"])
        delay = base
        while True:
            try:
                link = await Link.open(self.port)
                if self.token is None:
                    reply = await link.request(
                        "LOGIN", student_id=f"S{self.idx:04d}", credential="pw"
                    )
                    if reply["type"] != "LOGIN_OK":
                        raise ConnectionError(f"login failed: {reply}")
                    self.token = reply["session"]
                else:
                    reply = await link.request(
                        "RESUME", session=self.token, last_seq=max(self.acked.values(), default=0)
                    )
                    if reply["type"] != "RESUME_OK":
                        raise ConnectionError(f"resume failed: {reply}")
                    self._check_held(reply["held"])
                    t_kill = crash.get("t_kill")
                    if t_kill and self.recovered_after is None and time.monotonic() > t_kill:
                        self.recovered_after = time.monotonic() - t_kill
                return link
            except NET_ERRORS:
                self.reconnects += 1
                await asyncio.sleep(self.rng.uniform(0, delay))
                delay = min(cap, delay * 2)

    async def run(self, crash: dict[str, Any], drops_at: int | None) -> None:
        link = await self.connect(crash)
        k = int(self.cfg["answers_per_client"])
        lo, hi = self.cfg["think_s"]
        for step in range(1, k + 1):
            await asyncio.sleep(self.rng.uniform(lo, hi))
            qid = f"Q{step}"
            if drops_at == step:
                # send, then drop the connection without reading: the ACK is "lost"
                try:
                    link.writer.write(
                        protocol.encode(
                            "SAVE", {"session": self.token, "seq": step, "qid": qid, "answer": "A"}
                        )
                    )
                    await link.writer.drain()
                except NET_ERRORS:
                    pass
                link.abort()
                link = await self.connect(crash)
            while True:
                try:
                    ack = await link.request(
                        "SAVE", session=self.token, seq=step, qid=qid, answer="A"
                    )
                    if ack["type"] != "ACK":
                        raise ConnectionError(f"SAVE rejected: {ack}")
                    self.acked[qid] = step
                    break
                except NET_ERRORS:
                    link.abort()
                    link = await self.connect(crash)  # retry the SAME seq: idempotent
        while True:
            try:
                final = await link.request("SUBMIT", session=self.token, seq=k + 1)
                self.submitted = final.get("final") is True
                break
            except NET_ERRORS:
                link.abort()
                link = await self.connect(crash)
        link.abort()

    async def verify(self, crash: dict[str, Any]) -> dict[str, Any]:
        link = await self.connect(crash)
        reply = await link.request("RESUME", session=self.token, last_seq=0)
        link.abort()
        held = reply["held"]
        qids = [h[0] for h in held]
        held_map = {h[0]: h[1] for h in held}
        return {
            "lost": sum(1 for q, s in self.acked.items() if held_map.get(q, 0) < s),
            "duplicated": len(qids) - len(set(qids)),
            "complete": all(held_map.get(f"Q{i}") == i for i in range(1, len(self.acked) + 1))
            and len(self.acked) == int(self.cfg["answers_per_client"]),
        }


async def run_e5(server: ServerProc, cfg: dict[str, Any], seed: int, crash_on: bool) -> dict:
    rng = random.Random(seed)
    n, k = int(cfg["n_clients"]), int(cfg["answers_per_client"])
    students = [
        Student(i, server.port, cfg, random.Random(seed * 100003 + i)) for i in range(1, n + 1)
    ]
    droppers = set(rng.sample(range(n), max(1, round(float(cfg["disconnect_fraction"]) * n))))
    crash: dict[str, Any] = {}
    loop = asyncio.get_running_loop()

    async def crasher() -> None:
        await asyncio.sleep(float(cfg["crash_at_s"]))
        crash["t_kill"] = time.monotonic()
        server.kill()
        await asyncio.sleep(float(cfg["outage_s"]))
        await loop.run_in_executor(None, server.start)
        crash["t_up"] = time.monotonic()

    tasks = [
        asyncio.create_task(
            s.run(crash, rng.randint(1, k) if i in droppers else None)
        )
        for i, s in enumerate(students)
    ]
    crash_task = asyncio.create_task(crasher()) if crash_on else None
    await asyncio.gather(*tasks)
    if crash_task is not None:
        await crash_task

    checks = await asyncio.gather(*(s.verify(crash) for s in students))
    rec = sorted(s.recovered_after for s in students if s.recovered_after is not None)
    lost = sum(c["lost"] for c in checks) + sum(s.lost_seen for s in students)
    dup = sum(c["duplicated"] for c in checks) + sum(s.dup_seen for s in students)
    completed = sum(
        1 for s, c in zip(students, checks, strict=True) if s.submitted and c["complete"]
    )
    return {
        "n_clients": n,
        "answers_per_client": k,
        "dropped_clients": len(droppers),
        "server_crashed": crash_on,
        "outage_s": round(crash["t_up"] - crash["t_kill"], 3) if crash_on else 0.0,
        "completed": completed,
        "lost_answers": lost,
        "duplicated_answers": dup,
        "reconnect_attempts": sum(s.reconnects for s in students),
        "clients_recovered_after_crash": len(rec),
        "recovery_s": {
            "p50": statistics.median(rec) if rec else 0.0,
            "p95": rec[int(0.95 * (len(rec) - 1))] if rec else 0.0,
            "max": rec[-1] if rec else 0.0,
        },
        "pass": lost == 0 and dup == 0 and completed == n,
    }


def run_one(cfg: dict[str, Any], seed: int, out_root: Path, crash_on: bool = True) -> dict:
        # ignore_cleanup_errors: on Windows a just-killed server may still hold the DB files for a
    # moment, and deleting them then raises PermissionError (WinError 32) after the run is done.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        db = str(Path(tmp) / "e5.db")
        server = ServerProc(cfg["server_cmd"], db, free_port())
        server.start()
        try:
            summary = asyncio.run(run_e5(server, cfg, seed, crash_on))
        finally:
            server.stop()
    label = cfg.get("label", "v1_threaded")
    out_dir = out_root / cfg.get("experiment", "E5_failures") / label / str(seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "results.json").write_text(
        json.dumps({"seed": seed, "config": cfg, **summary}, indent=2), encoding="utf-8"
    )
    (out_dir / "config.yaml").write_text(yaml.safe_dump(cfg), encoding="utf-8")
    (out_dir / "env.txt").write_text(
        f"python={platform.python_version()}\nos={platform.platform()}\ncpus={os.cpu_count()}\n",
        encoding="utf-8",
    )
    print(f"[E5] {label} seed={seed}: {json.dumps(summary)}")
    return summary


def main() -> None:
    p = argparse.ArgumentParser(description="E5 failures and recovery")
    p.add_argument("--config", default=DEFAULT_CONFIG)
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--n-clients", type=int, default=None)
    p.add_argument("--no-crash", action="store_true", help="only the 5%% disconnect scenario")
    p.add_argument("--out", default="results")
    a = p.parse_args()
    cfg = yaml.safe_load(Path(a.config).read_text(encoding="utf-8"))
    if a.n_clients is not None:
        cfg["n_clients"] = a.n_clients
    seed = a.seed if a.seed is not None else int(cfg.get("seed", 1))
    result = run_one(cfg, seed, Path(a.out), crash_on=not a.no_crash)
    raise SystemExit(0 if result["pass"] else 1)


if __name__ == "__main__":
    main()
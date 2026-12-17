"""Task B8 (Experiment E3): deadline spike -- Nagle / delayed ACK and durability cost.

2,000 clients log in and pre-save answers, then ALL submit inside a short window (5 s).
We compare TCP_NODELAY on/off and per-save vs group commit, and record the SUBMIT
response-time distribution (p50/p95/p99), Jain's fairness index and failures.

Two ways to run:
  * Against a running server (the Docker lab):
        python experiments/e3_deadline_spike.py --host 10.10.40.10 --port 9000 --seed 1
    The server's nodelay / flush mode are whatever it was started with; they are only
    recorded here. Start labnet/capture.sh on the server side to get the pcap that shows
    the Nagle / delayed-ACK interaction (packet-trace evidence for item 5).
  * Self-contained (smoke test / quick local runs): add --inproc, optionally --sweep to run
    all four combinations of {nodelay on/off} x {per_save, group}.
        python experiments/e3_deadline_spike.py --inproc --sweep --seed 1

Output: results/E3_deadline_spike/<config>/<seed>/{results.json,latencies.csv,config.yaml,env.txt}

Limitation: in --inproc mode the load generator and server share one CPU and loopback,
so absolute numbers are optimistic; use the lab for the report and --inproc for checking.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import platform
import random
import statistics
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import protocol  # noqa: E402
from protocol import FrameDecoder  # noqa: E402

DEFAULT_CONFIG = "experiments/configs/e3_deadline_spike.yaml"


def jain_index(values: list[float]) -> float:
    """Jain's fairness index: (sum x)^2 / (n * sum x^2); 1.0 = perfectly fair."""
    if not values:
        return 0.0
    total = sum(values)
    squares = sum(v * v for v in values)
    return (total * total) / (len(values) * squares) if squares else 1.0


def percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    idx = min(len(sorted_values) - 1, max(0, round(pct / 100 * (len(sorted_values) - 1))))
    return sorted_values[idx]


class _Conn:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader, self.writer = reader, writer
        self.dec = FrameDecoder()
        self.pending: list[dict[str, Any]] = []

    async def request(self, msg_type: str, **fields: Any) -> dict[str, Any]:
        self.writer.write(protocol.encode(msg_type, fields))
        await self.writer.drain()
        while not self.pending:
            data = await asyncio.wait_for(self.reader.read(4096), timeout=60)
            if not data:
                raise ConnectionError("server closed the connection")
            self.pending.extend(self.dec.feed(data))
        return self.pending.pop(0)


async def _client(
    idx: int,
    host: str,
    port: int,
    login_delay: float,
    spike_at: float,
    submit_offset: float,
    saves: int,
    nodelay: bool,
    out: dict[str, Any],
    run_id: str = "",
    rng_seed: int = 0,
    ready_queue: asyncio.Queue | None = None,
    spike_signal: asyncio.Future | None = None,
) -> None:
    rec: dict[str, Any] = {"client": idx, "submit_offset_s": submit_offset, "ok": False}
    out[idx] = rec
    jitter = random.Random(rng_seed)
    writer = None
    ready_sent = False
    try:
        await asyncio.sleep(login_delay)
        rec["connect_retries"] = 0
        for attempt in range(8):
            try:
                reader, writer = await asyncio.wait_for(
                    asyncio.open_connection(host, port), timeout=10
                )
                break
            except (OSError, TimeoutError):
                if attempt == 7:
                    raise
                rec["connect_retries"] += 1
                await asyncio.sleep(jitter.uniform(0.05, min(2.0, 0.1 * 2**attempt)))
        sock = writer.get_extra_info("socket")
        if sock is not None:
            import socket as _s

            sock.setsockopt(_s.IPPROTO_TCP, _s.TCP_NODELAY, 1 if nodelay else 0)
        conn = _Conn(reader, writer)
        student_id = f"{run_id}-S{idx:04d}" if run_id else f"S{idx:04d}"
        rec["busy"] = 0

        async def request(kind: str, **fields: Any) -> dict:
            for _ in range(8):
                response = await conn.request(kind, **fields)
                if response.get("type") != "BUSY":
                    return response
                rec["busy"] += 1
                delay = response.get("retry_after_ms", 500) / 1000
                await asyncio.sleep(max(0.05, delay) * jitter.uniform(1, 1.5))
            raise TimeoutError(f"{kind} exceeded bounded BUSY retry budget")

        reply = await request("LOGIN", student_id=student_id, credential="pw")
        token = reply["session"]
        save_ms: list[float] = []
        for q in range(1, saves + 1):
            t0 = time.perf_counter()
            ack = await request("SAVE", session=token, seq=q, qid=f"Q{q}", answer="A")
            if ack["type"] != "ACK" or ack.get("seq") != q:
                raise RuntimeError(f"SAVE failed: {ack}")
            save_ms.append((time.perf_counter() - t0) * 1000)
        rec["save_ms_mean"] = statistics.mean(save_ms) if save_ms else 0.0
        rec["save_ms"] = save_ms
        rec["ready"] = True
        if ready_queue is not None:
            ready_queue.put_nowait(idx)
            ready_sent = True
        if spike_signal is not None:
            spike_at = await spike_signal

        loop = asyncio.get_running_loop()
        await asyncio.sleep(max(0.0, spike_at + submit_offset - loop.time()))
        rec["actual_submit_offset_s"] = loop.time() - spike_at
        t0 = time.perf_counter()
        final = await request("SUBMIT", session=token, seq=saves + 1)
        rec["submit_ms"] = (time.perf_counter() - t0) * 1000
        rec["ack_offset_s"] = loop.time() - spike_at
        rec["ok"] = (final.get("type") == "ACK" and final.get("final") is True
                     and final.get("seq") == saves + 1)
        if not rec["ok"]:
            rec["error"] = str(final)
        writer.close()
    except Exception as exc:  # noqa: BLE001
        rec["error"] = repr(exc)
    finally:
        if ready_queue is not None and not ready_sent:
            ready_queue.put_nowait(idx)
        if writer is not None:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass


async def run_spike(
    host: str, port: int, cfg: dict[str, Any], seed: int, nodelay: bool
) -> dict[str, Any]:
    rng = random.Random(seed)
    n = int(cfg["n_clients"])
    arrival_s, spike_s = float(cfg["arrival_s"]), float(cfg["spike_s"])
    saves = int(cfg.get("saves_per_client", 3))
    loop = asyncio.get_running_loop()
    spike_at = loop.time() + arrival_s + 2.0
    setup_started = loop.time()
    ready_queue: asyncio.Queue = asyncio.Queue()
    spike_signal = loop.create_future()
    out: dict[int, dict[str, Any]] = {}
    run_id = str(cfg.get("run_id") or f"e3-{seed}-{uuid.uuid4().hex[:12]}")
    tasks = [
        asyncio.create_task(
            _client(
                i, host, port, rng.uniform(0, arrival_s), spike_at,
                rng.uniform(0, spike_s), saves, nodelay, out, run_id, seed * 100003 + i,
                ready_queue, spike_signal,
            )
        )
        for i in range(1, n + 1)
    ]
    try:
        for _ in range(n):
            await asyncio.wait_for(ready_queue.get(), timeout=300)
        setup_s = loop.time() - setup_started
        # End-of-exam burst begins only after preparation has finished. Failed
        # preparations remain failures and cannot masquerade as participants.
        spike_signal.set_result(loop.time() + 1)
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    ok = [r for r in out.values() if r.get("ok")]
    lat = sorted(r["submit_ms"] for r in ok)
    save_lat = sorted(value for r in out.values() for value in r.get("save_ms", []))
    return {
        "run_id": run_id,
        "n_clients": n,
        "completed": len(ok),
        "failed": n - len(ok),
        "setup_s": setup_s,
        "ready_clients": sum(bool(r.get("ready")) for r in out.values()),
        "submission_attempts": sum("actual_submit_offset_s" in r for r in out.values()),
        "save_ms": {
            "mean": statistics.mean(save_lat) if save_lat else 0.0,
            "p95": percentile(save_lat, 95), "p99": percentile(save_lat, 99),
            "count": len(save_lat),
        },
        "submit_ms": {
            "mean": statistics.mean(lat) if lat else 0.0,
            "p50": percentile(lat, 50),
            "p95": percentile(lat, 95),
            "p99": percentile(lat, 99),
            "max": lat[-1] if lat else 0.0,
        },
        "jain_index": jain_index(lat),
        "busy_responses": sum(r.get("busy", 0) for r in out.values()),
        "connect_retries": sum(r.get("connect_retries", 0) for r in out.values()),
        "late_submissions": sum(r.get("actual_submit_offset_s", 0) > spike_s
                                for r in out.values()),
        "last_ack_offset_s": max((r.get("ack_offset_s", 0) for r in ok), default=None),
        "first_errors": [r["error"] for r in out.values() if r.get("error")][:5],
        "per_client": [out[i] for i in sorted(out)],
    }


class InprocServer:
    """V3 server in a background thread using the real SessionManager and AnswerStore."""

    def __init__(self, nodelay: bool, flush: dict[str, Any], workdir: Path, port: int) -> None:
        self.nodelay, self.flush, self.workdir, self.port = nodelay, flush, workdir, port
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._parts: tuple[Any, ...] | None = None

    def start(self) -> None:
        from limits import AdmissionController, LimitsConfig
        from server_async import ExamAsyncServer, ServerConfig
        from session import SessionManager
        from store import AnswerStore

        self._thread.start()

        async def boot() -> tuple[Any, ...]:
            store = AnswerStore(str(self.workdir / "e3.db"))
            store.set_flush_mode(
                self.flush.get("policy", "group"),
                int(self.flush.get("window_ms", 10)),
                int(self.flush.get("max_batch", 100)),
            )
            sessions = SessionManager(db_path=str(self.workdir / "e3.sessions"))
            big = 1_000_000
            limits = AdmissionController(
                LimitsConfig(
                    max_global_connections=big, max_per_ip_connections=big,
                    session_rate_per_sec=big, session_burst=big,
                    student_login_rate_per_sec=big, student_login_burst=big,
                    ip_login_rate_per_sec=big, ip_login_burst=big,
                )
            )
            server = ExamAsyncServer(
                session_mgr=sessions, store=store, protocol=protocol, limits=limits,
                config=ServerConfig(
                    host="127.0.0.1", port=self.port, nodelay=self.nodelay, backlog=4096
                ),
            )
            await server.start()
            return server, store, sessions

        self._parts = asyncio.run_coroutine_threadsafe(boot(), self._loop).result(timeout=30)

    def stop(self) -> None:
        assert self._parts is not None
        server, store, sessions = self._parts
        asyncio.run_coroutine_threadsafe(server.stop(), self._loop).result(timeout=30)
        store.close()
        sessions.close()
        asyncio.run_coroutine_threadsafe(
            self._loop.shutdown_default_executor(), self._loop
        ).result(timeout=30)
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=10)
        self._loop.close()


def _free_port() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def write_outputs(
    out_dir: Path, cfg: dict[str, Any], summary: dict[str, Any], seed: int, label: str
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    per_client = summary.pop("per_client")
    result = {"config_name": label, "seed": seed, "config": cfg, **summary}
    (out_dir / "clients.jsonl").write_text(
        "\n".join(json.dumps(r) for r in per_client) + "\n", encoding="utf-8"
    )
    (out_dir / "results.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (out_dir / "summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (out_dir / "config.yaml").write_text(yaml.safe_dump(cfg), encoding="utf-8")
    with (out_dir / "latencies.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["client", "submit_offset_s", "save_ms_mean", "submit_ms", "ok"])
        for r in per_client:
            w.writerow([
                r["client"], f'{r["submit_offset_s"]:.3f}',
                f'{r.get("save_ms_mean", 0):.3f}', f'{r.get("submit_ms", 0):.3f}', int(r["ok"]),
            ])
    (out_dir / "env.txt").write_text(
        f"python={platform.python_version()}\nos={platform.platform()}\n"
        f"cpus={os.cpu_count()}\n",
        encoding="utf-8",
    )


def run_one(
    cfg: dict[str, Any], seed: int, host: str, port: int, inproc: bool, out_root: Path
) -> dict[str, Any]:
    nodelay = bool(cfg.get("nodelay", True))
    flush = cfg.get("flush_mode", {"policy": "group"})
    label = f"nodelay_{'on' if nodelay else 'off'}_{flush.get('policy', 'group')}"
    server: InprocServer | None = None
    tmp: tempfile.TemporaryDirectory[str] | None = None
    if inproc:
        tmp = tempfile.TemporaryDirectory()
        port = _free_port()
        host = "127.0.0.1"
        server = InprocServer(nodelay, flush, Path(tmp.name), port)
        server.start()
    try:
        summary = asyncio.run(run_spike(host, port, cfg, seed, nodelay))
    finally:
        if server is not None:
            server.stop()
        if tmp is not None:
            try:
                tmp.cleanup()
            except OSError:
                pass
    brief = {k: summary[k] for k in ("completed", "failed", "submit_ms", "jain_index")}
    write_outputs(out_root / cfg.get("experiment", "E3_deadline_spike") / label / str(seed),
                  cfg, dict(summary), seed, label)
    print(f"[E3] {label} seed={seed}: {json.dumps(brief)}")
    return summary


def main() -> None:
    p = argparse.ArgumentParser(description="E3 deadline spike")
    p.add_argument("--config", default=DEFAULT_CONFIG)
    p.add_argument("--host", default="10.10.40.10")
    p.add_argument("--port", type=int, default=9000)
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--n-clients", type=int, default=None)
    p.add_argument("--inproc", action="store_true", help="start V3 in this process")
    p.add_argument("--sweep", action="store_true", help="run all nodelay x flush combos")
    p.add_argument("--out", default="results")
    a = p.parse_args()

    cfg = yaml.safe_load(Path(a.config).read_text(encoding="utf-8"))
    if a.n_clients is not None:
        cfg["n_clients"] = a.n_clients
    seed = a.seed if a.seed is not None else int(cfg.get("seed", 1))
    combos = [(True, "per_save"), (True, "group"), (False, "per_save"), (False, "group")]
    if not a.sweep:
        combos = [(bool(cfg.get("nodelay", True)), cfg["flush_mode"]["policy"])]
    if a.sweep and not a.inproc:
        raise SystemExit("--sweep needs --inproc (the lab server fixes its own settings)")
    for nodelay, policy in combos:
        c = {**cfg, "nodelay": nodelay, "flush_mode": {**cfg["flush_mode"], "policy": policy}}
        run_one(c, seed, a.host, a.port, a.inproc, Path(a.out))


if __name__ == "__main__":
    main()

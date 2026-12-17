"""Task C7 (Experiment E1): concurrency comparison, V1 (threaded) vs V3 (asyncio).

Ramps the number of simultaneous clients (default 100, 500, 1000, 2000) against each server
model and records, per run: failures, login/submit latency percentiles, Jain's fairness index,
and server-side peak CPU, memory, threads and open handles/FDs (needs ``pip install psutil``).

For every (server, n_clients, seed) it
  1. starts the server in a fresh temp directory (own exam.db) on a free port,
  2. runs loadgen.launcher against it,
  3. samples the server process at 1 Hz while the load runs,
  4. stops the server and merges the server stats into summary.json.

Output: results/E1_concurrency/<server>_n<N>/<seed>/ (same layout as the other experiments),
then experiments/process.py is called to build the table and the scaling plots.

Usage:
    python experiments/e1_concurrency.py --quick            # 2 sizes x 2 seeds, a few minutes
    python experiments/e1_concurrency.py                    # full: 4 sizes x 5 seeds x 2 servers
    python experiments/e1_concurrency.py --servers v3 --sizes 100 500 --seeds 1 2 3
    python experiments/e1_concurrency.py --process-only     # just re-aggregate existing results

Why several source IPs: V3 enforces limits.py (max 300 connections per source IP, login burst
per IP). With one source IP (127.0.0.1) V3 treats the whole generator as one big NAT and throttles
it -- a real NAT side effect (E7), but it would hide the concurrency-model comparison here. So by
default clients are spread over 16 loopback addresses; use --source-ips 0 to see the single-IP
effect (login p95 jumps to ~20 s and retries explode at 500 clients).

Limitation: generator and server run on the same machine, so numbers are optimistic and the
generator competes with the server for CPU (state this in the report; see C4 validation).
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SERVERS = {
    "v1_threaded": "server_threaded.py",
    "v2_pool": "server_pool.py",
    "v3_async": "server_async.py",
}
SHORT = {"v1": "v1_threaded", "v2": "v2_pool", "v3": "v3_async"}
EXP = "E1_concurrency"
DEFAULT_CONFIG = ROOT / "experiments" / "configs" / "e1_concurrency.yaml"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_server(
    script: str, port: int, cwd: str, metrics_dir: Path | None = None
) -> subprocess.Popen:
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    if metrics_dir is not None:
        env["METRICS_DIR"] = str(metrics_dir)
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / script), "--host", "127.0.0.1", "--port", str(port)],
        cwd=cwd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            return proc
        except OSError:
            if proc.poll() is not None:
                raise RuntimeError(f"{script} exited early (code {proc.returncode})") from None
            time.sleep(0.1)
    proc.kill()
    raise RuntimeError(f"{script} did not start listening on port {port}")


class ServerSampler(threading.Thread):
    """Samples CPU %, RSS, thread count and open handles/FDs of the server at 1 Hz."""

    def __init__(self, pid: int) -> None:
        super().__init__(daemon=True)
        self.pid = pid
        self.stop_event = threading.Event()
        self.samples: list[dict[str, float]] = []
        try:
            import psutil

            self.proc = psutil.Process(pid)
            self.proc.cpu_percent(None)  # prime the counter
        except Exception:  # noqa: BLE001 - psutil missing or process gone
            self.proc = None

    def run(self) -> None:
        if self.proc is None:
            return
        while not self.stop_event.wait(1.0):
            try:
                p = self.proc
                handles = p.num_handles() if hasattr(p, "num_handles") else p.num_fds()
                self.samples.append({
                    "cpu": p.cpu_percent(None),
                    "rss_mb": p.memory_info().rss / 1e6,
                    "threads": p.num_threads(),
                    "handles": handles,
                })
            except Exception:  # noqa: BLE001
                return

    def stats(self) -> dict[str, float]:
        if not self.samples:
            return {}
        cpu = [s["cpu"] for s in self.samples]
        return {
            "cpu_pct_mean": sum(cpu) / len(cpu),
            "cpu_pct_peak": max(cpu),
            "rss_mb_peak": max(s["rss_mb"] for s in self.samples),
            "threads_peak": max(s["threads"] for s in self.samples),
            "handles_peak": max(s["handles"] for s in self.samples),
        }


def run_one(server: str, n: int, seed: int, cfg: dict[str, Any], workers: int, out: Path) -> dict:
    cfg = {**cfg, "n_clients": n, "server_model": server}
    port = free_port()
    with tempfile.TemporaryDirectory(prefix="e1_") as tmp:
        proc = start_server(SERVERS[server], port, tmp, out / "server_metrics")
        sampler = ServerSampler(proc.pid)
        sampler.start()
        cfg_path = Path(tmp) / "scenario.yaml"
        cfg_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
        try:
            launch = subprocess.run(
                [sys.executable, "-m", "loadgen.launcher", "--config", str(cfg_path),
                 "--host", "127.0.0.1", "--port", str(port), "--seed", str(seed),
                 "--workers", str(workers), "--out", str(out)],
                cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT)},
                capture_output=True, text=True,
            )
        finally:
            sampler.stop_event.set()
            sampler.join(timeout=3)
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
    summary_file = out / "summary.json"
    if launch.returncode != 0 or not summary_file.exists():
        (out / "launcher_error.txt").parent.mkdir(parents=True, exist_ok=True)
        (out / "launcher_error.txt").write_text(launch.stdout + launch.stderr, encoding="utf-8")
        return {"ok": 0, "failed": n, "error": True}
    summary = json.loads(summary_file.read_text(encoding="utf-8"))
    summary["server"] = sampler.stats()
    (out / "server_resources.json").write_text(json.dumps(sampler.samples, indent=2))
    summary["n_clients"] = n
    summary_file.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description="E1 concurrency comparison (Task C7)")
    ap.add_argument("--config", default=str(DEFAULT_CONFIG))
    ap.add_argument("--servers", nargs="+", default=["v1", "v3"], choices=list(SHORT))
    ap.add_argument("--sizes", nargs="+", type=int, default=[100, 500, 1000, 2000])
    ap.add_argument("--seeds", nargs="+", type=int, default=[1, 2, 3, 4, 5])
    ap.add_argument("--workers", type=int, default=4, help="load-generator processes")
    ap.add_argument("--source-ips", type=int, default=16,
                    help="spread clients over this many loopback source IPs (127.0.0.2...). "
                         "0 = single IP, which trips V3's per-IP limits (see docstring)")
    ap.add_argument("--quick", action="store_true", help="sizes 50 100, seeds 1 2")
    ap.add_argument("--results", default=str(ROOT / "results" / EXP))
    ap.add_argument("--process-only", action="store_true")
    ap.add_argument("--no-process", action="store_true", help="Aggregate once after the campaign")
    a = ap.parse_args()
    if a.quick:
        a.sizes, a.seeds = [50, 100], [1, 2]
    results = Path(a.results)
    cfg = yaml.safe_load(Path(a.config).read_text(encoding="utf-8")) or {}
    # Realistic default for the ramp: 10 s arrival, 20 s exam, no slow readers
    # (slow readers are studied separately in E8 and would stretch every run).
    if a.source_ips > 0:
        cfg["source_ips"] = [f"127.0.0.{i}" for i in range(2, 2 + a.source_ips)]
    cfg.setdefault("client", {})["slow_reader_frac"] = cfg["client"].get("slow_reader_frac", 0.0)

    if not a.process_only:
        try:
            import psutil  # noqa: F401
        except ImportError:
            print("note: psutil not installed -> server CPU/memory not recorded "
                  "(pip install psutil)")
        total = len(a.servers) * len(a.sizes) * len(a.seeds)
        done = 0
        for key in a.servers:
            server = SHORT[key]
            for n in a.sizes:
                for seed in a.seeds:
                    done += 1
                    out = results / f"{server}_n{n}" / str(seed)
                    if (out / "summary.json").exists():
                        print(f"[{done}/{total}] skip {server} n={n} seed={seed} (already done)")
                        continue
                    t0 = time.monotonic()
                    s = run_one(server, n, seed, cfg, a.workers, out)
                    print(f"[{done}/{total}] {server} n={n} seed={seed}: ok={s.get('ok')} "
                          f"failed={s.get('failed')} ({time.monotonic() - t0:.0f}s)", flush=True)

    if a.no_process:
        return

    from experiments.process import main as process_main

    process_main([str(results), "--metrics", "ok", "failed", "login_ms.p95", "submit_ms.p95",
                  "jain_submit", "server.cpu_pct_peak", "server.rss_mb_peak",
                  "server.threads_peak"])


if __name__ == "__main__":
    main()

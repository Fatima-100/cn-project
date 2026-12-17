"""Fresh-run Docker orchestration for the complete assessment matrix.

Run from the host: python -m experiments.suite --only E3_deadline_spike
Local rehearsals are explicitly labelled and cannot pass the lab evidence gate.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

from experiments.evidence import (
    ROOT,
    matrix,
    record_run,
    source_identity,
    validate_suite,
    write_json_atomic,
)

SERVER = "10.10.40.20"
PORT = 9010
GROUPS = {
    "campus": "exam_client_lab_1",
    "broadband": "exam_client_hostel",
    "mobile": "exam_client_mobile",
}


def find_docker() -> str:
    found = shutil.which("docker")
    if found:
        return found
    candidate = Path(os.environ.get("LOCALAPPDATA", "")) / (
        "Programs/DockerDesktop/resources/bin/docker.exe"
    )
    if candidate.is_file():
        return str(candidate)
    raise RuntimeError("Docker CLI not installed or not on PATH")


class Lab:
    def __init__(self, root: Path):
        self.docker = find_docker()
        self.root = root.resolve()
        self.identity = source_identity()
        self.server_container = "exam_server"
        self.profile_baselines: dict[str, str] = {}
        if not self.root.is_relative_to(ROOT / "results"):
            raise ValueError("Lab output must be inside the project's results directory")

    def command(self, *args: str, timeout: float = 90) -> str:
        proc = subprocess.run(
            [self.docker, *args], capture_output=True, text=True, encoding="utf-8",
            errors="replace", cwd=ROOT, timeout=timeout
        )
        if proc.returncode:
            raise RuntimeError(f"Docker command failed {args}: {proc.stderr or proc.stdout}")
        return proc.stdout

    def execute(self, container: str, *args: str, timeout: float = 120) -> str:
        if container == "exam_server":
            container = self.server_container
        return self.command("exec", container, *args, timeout=timeout)

    @staticmethod
    def inside(path: Path) -> str:
        return "/app/" + path.resolve().relative_to(ROOT).as_posix()

    def prepare(self, build: bool) -> None:
        self.command("info", timeout=20)
        args = ["compose", "-f", "labnet/docker-compose.yml", "--profile", "security", "up", "-d"]
        if build:
            args.append("--build")
        self.command(*args, timeout=600)
        self.image = self.command("inspect", "exam_server", "--format", "{{.Config.Image}}").strip()
        networks = json.loads(
            self.command("inspect", "exam_server", "--format", "{{json .NetworkSettings.Networks}}")
        )
        self.network = next(n for n in networks if n.endswith("server_net"))
        for container in ["exam_server", *GROUPS.values()]:
            actual = self.execute(
                container,
                "python",
                "-c",
                "from experiments.evidence import source_digest; print(source_digest())",
            ).strip()
            if actual != self.identity["source_sha256"]:
                raise RuntimeError(f"Stale source in {container}; rebuild the lab images")
        # Fail closed before any security workload. Every endpoint and the router
        # must independently pass the existing isolation guard.
        isolation = []
        for container in ["exam_server", "exam_router", *GROUPS.values(), "exam_attacker"]:
            script = (
                "/usr/local/bin/preflight_isolation.sh"
                if container == "exam_attacker"
                else "/app/labnet/preflight_isolation.sh"
            )
            isolation.append(container + "\n" + self.execute(container, "bash", script))
        (self.root / "isolation.txt").parent.mkdir(parents=True, exist_ok=True)
        (self.root / "isolation.txt").write_text("\n".join(isolation))
        self.execute("exam_server", "iperf3", "-s", "-D")
        inputs = self.root / "model_inputs"
        inputs.mkdir(parents=True, exist_ok=True)
        for seed in range(1, 6):
            target = inputs / f"linux_fsync_{seed}.json"
            if not target.exists():
                code = (
                    "import json; from pathlib import Path; "
                    "from data.gen_data import bench_fsync; "
                    f"Path({self.inside(target)!r}).write_text(json.dumps(bench_fsync(200),indent=2))"
                )
                self.execute("exam_server", "python", "-c", code)
        (inputs / "source.json").write_text(json.dumps(self.identity, indent=2))
        client_image = self.command(
            "inspect", GROUPS["campus"], "--format", "{{.Config.Image}}"
        ).strip()
        for seed in range(1, 6):
            target = inputs / f"fin_timeout5_{seed}.json"
            if not target.exists():
                self.command(
                    "run", "--rm", "--network", "none", "--cpus", "2", "--memory", "512m",
                    "--sysctl", "net.ipv4.tcp_fin_timeout=5", "--mount",
                    f"type=bind,source={ROOT / 'results'},target=/app/results",
                    client_image, "python", "experiments/fin_timeout_check.py",
                    "--out", self.inside(target), timeout=30,
                )

    def allocate(self, settings: dict) -> None:
        """Use a separate namespace; apply read-only-in-container sysctls at creation."""
        import uuid

        name = "exam_suite_" + uuid.uuid4().hex[:12]
        command = [
            "run",
            "-d",
            "--name",
            name,
            "--network",
            self.network,
            "--ip",
            SERVER,
            "--cpus",
            "2",
            "--memory",
            "2g",
            "--ulimit",
            "nofile=65536:65536",
            "--cap-add",
            "NET_ADMIN",
            "--cap-add",
            "NET_RAW",
            "--mount",
            f"type=bind,source={ROOT / 'results'},target=/app/results",
        ]
        values = {
            "net.core.somaxconn": settings.get("somaxconn", 4096),
            "net.ipv4.tcp_max_syn_backlog": settings.get("syn_backlog", 4096),
            "net.ipv4.tcp_syncookies": settings.get("syncookies", 1),
        }
        for key, value in values.items():
            command.extend(["--sysctl", f"{key}={value}"])
        routes = "ip route del default 2>/dev/null || true; "
        routes += " && ".join(
            f"ip route replace 10.10.{n}.0/24 via 10.10.40.2" for n in (10, 20, 30)
        )
        self.server_container = name
        self.command(*command, self.image, "bash", "-c", routes + " && exec sleep infinity")
        self.run_isolation = self.execute(
            "exam_server", "bash", "/app/labnet/preflight_isolation.sh"
        )
        self.execute("exam_server", "iperf3", "-s", "-D")

    def release(self) -> None:
        if self.server_container.startswith("exam_suite_"):
            try:
                self.command("rm", "-f", self.server_container)
            except RuntimeError as exc:
                if "no such container" not in str(exc).lower():
                    raise
            self.server_container = "exam_server"

    def profiles(self, folder: Path) -> None:
        logs = []
        router = self.execute("exam_router", "ip", "-o", "-4", "addr", "show")
        for group, container in GROUPS.items():
            logs.append(self.execute(container, "bash", "labnet/apply_profile.sh", "eth0", group))
            prefix = {"campus": "10.10.10.2/", "broadband": "10.10.20.2/", "mobile": "10.10.30.2/"}[
                group
            ]
            iface = next(
                line.split()[1].split("@")[0] for line in router.splitlines() if prefix in line
            )
            logs.append(
                self.execute("exam_router", "bash", "/app/labnet/apply_profile.sh", iface, group)
            )
            if group not in self.profile_baselines:
                self.profile_baselines[group] = self.execute(
                    container,
                    "bash",
                    "labnet/verify_profile.sh",
                    SERVER,
                    group,
                    "/tmp/profile.log",
                    timeout=35,
                )
            logs.append("Initial calibration:\n" + self.profile_baselines[group])
            logs.append(
                self.execute(
                    container, "bash", "-c",
                    f"date -u; tc -s qdisc show dev eth0; ping -c 3 -i 0.2 -W 2 {SERVER} || true",
                )
            )
            logs.append(self.execute("exam_router", "tc", "-s", "qdisc", "show", "dev", iface))
        (folder / "profiles.txt").write_text("\n".join(logs), encoding="utf-8")

    def server(self, folder: Path, settings: dict) -> None:
        database = "/tmp/exam-suite.db"
        argv = [
            "server_async.py",
            "--host",
            "0.0.0.0",
            "--port",
            str(PORT),
            "--db",
            database,
            "--backlog",
            str(settings.get("backlog", 1024)),
            "--max-per-ip",
            str(settings.get("ip_cap", 3000)),
            "--session-rate",
            "100",
            "--session-burst",
            "100",
            "--ip-login-rate",
            "10000",
            "--ip-login-burst",
            "10000",
            "--flush-mode",
            settings.get("flush_mode", "group"),
            "--pre-login-timeout",
            str(settings.get("pre_login_timeout", 10)),
            "--read-timeout",
            str(settings.get("read_timeout", 90)),
            "--user-timeout-ms",
            str(settings.get("user_timeout_ms", 30000)),
        ]
        if not settings.get("nodelay", True):
            argv.append("--no-nodelay")
        if settings.get("retain_ip_slot"):
            argv.append("--retain-ip-slot")
        spec = {"port": PORT, "argv": argv, "persist_db": database}
        (folder / "server.json").write_text(json.dumps(spec, indent=2))
        self.command(
            "exec",
            "-d",
            self.server_container,
            "python",
            "experiments/server_worker.py",
            self.inside(folder / "server.json"),
        )
        self.wait_file(folder / "ready.json", 50)

    @staticmethod
    def wait_file(path: Path, timeout: float) -> None:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if path.exists():
                return
            time.sleep(0.1)
        raise TimeoutError(f"Timed out waiting for {path}")

    def stop(self, folder: Path) -> None:
        (folder / "stop").touch()
        self.wait_file(folder / "stopped.json", 50)

    def snapshot(self) -> str:
        return self.execute(
            "exam_server",
            "bash",
            "-c",
            "uname -a; python --version; ss -s; ss -ltn; nstat -az; "
            "cat /proc/net/sockstat; sysctl net.core.somaxconn "
            "net.ipv4.tcp_max_syn_backlog net.ipv4.tcp_syncookies "
            "net.ipv4.ip_local_port_range",
        )

    def client(self, container: str, script: str, args: list[str], log: Path) -> subprocess.Popen:
        with log.open("w", encoding="utf-8") as stream:
            return subprocess.Popen(
                [self.docker, "exec", container, "python", script, *args],
                stdout=stream,
                stderr=subprocess.STDOUT,
                cwd=ROOT,
            )

    @staticmethod
    def await_all(procs: list[subprocess.Popen], timeout: float = 600) -> None:
        errors = []
        try:
            for proc in procs:
                if proc.wait(timeout=timeout):
                    errors.append(proc.returncode)
            if errors:
                raise RuntimeError(f"Client processes failed: {errors}; inspect client logs")
        finally:
            for proc in procs:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=10)


def run_local_e3(root: Path, seeds: list[int], clients: int) -> None:
    from experiments.e3_deadline_spike import run_one

    identity = source_identity()
    for seed in seeds:
        for nd in (True, False):
            for flush in ("group", "per_save"):
                label = f"nodelay_{'on' if nd else 'off'}_{flush}"
                folder = root / "E3_deadline_spike" / label / str(seed)
                if folder.exists():
                    raise FileExistsError(f"Use a new output directory: {folder}")
                cfg = {
                    "experiment": "E3_deadline_spike",
                    "n_clients": clients,
                    "arrival_s": 10,
                    "spike_s": 5,
                    "saves_per_client": 3,
                    "nodelay": nd,
                    "flush_mode": {"policy": flush, "window_ms": 10, "max_batch": 100},
                }
                run_one(cfg, seed, "127.0.0.1", 0, True, root)
                (folder / "settings.json").write_text(json.dumps(cfg, indent=2))
                (folder / "environment.txt").write_text(sys.version + "\nlocal loopback rehearsal")
                record_run(
                    folder, "E3_deadline_spike", label, seed, "local_rehearsal", cfg, identity
                )


def run_lab(lab: Lab, experiment: str, config: str, seed: int, clients: int) -> None:
    folder = lab.root / experiment / config / str(seed)
    if folder.exists():
        raise FileExistsError(f"Refusing to reuse an experiment directory: {folder}")
    folder.mkdir(parents=True)
    identity = source_identity()
    if identity["source_sha256"] != lab.identity["source_sha256"]:
        raise RuntimeError("Source changed after image verification; use a new suite run")
    settings: dict = {
        "n_clients": clients,
        "scope": "full" if clients == 2000 else "rehearsal",
        "run_id": f"{experiment}/{config}/{seed}",
        "seed": seed,
        "campaign_shuffle_seed": getattr(lab, "shuffle_seed", None),
        "authentication": "disabled for synthetic IDs; tested separately",
    }
    if experiment == "E1_concurrency":
        settings["n_clients"] = int(config.rsplit("_n", 1)[1])
    elif experiment in {"E4_timewait", "E7_security"}:
        settings["n_clients"] = 100
    elif experiment == "E8_tcp_tuning":
        settings["n_clients"] = 20
    if experiment == "E2_burst":
        arrival, backlog, somax = config.split("_")
        settings.update(
            arrival_s=int(arrival[1:]), backlog=int(backlog[1:]), somaxconn=int(somax[5:])
        )
    if experiment == "E3_deadline_spike":
        settings.update(
            nodelay="_on_" in config,
            flush_mode="per_save" if config.endswith("per_save") else "group",
        )
    if config == "dead_peer_idle5":
        settings["read_timeout"] = 5
    if config == "dead_peer_keepalive90":
        settings.update(read_timeout=300, user_timeout_ms=0)
    if config == "slow_unprotected":
        settings["pre_login_timeout"] = 300
    if config == "nat_strict":
        settings.update(ip_cap=20, retain_ip_slot=True)
    if config.startswith("syn_cookies_"):
        settings["backlog"] = 128
        settings["syn_backlog"] = 128
        settings["syncookies"] = int(config.endswith("on"))
    if experiment == "E6_heterogeneous" and config == "mixed":
        settings.update(arrival_s=60, duration_s=20, saves_per_client=5)
    (folder / "settings.json").write_text(json.dumps(settings, indent=2))
    started = False
    capturing = False
    cleanup_commands: list[list[str]] = []
    try:
        lab.allocate(settings)
        (folder / "isolation.txt").write_text(lab.run_isolation)
        if experiment in {"E1_concurrency", "E5_failures"}:
            (folder / "environment.txt").write_text(lab.snapshot())
            lab.execute(
                "exam_server", "bash", "labnet/capture.sh", "start",
                lab.inside(folder / "capture"), "", "any", "any",
            )
            capturing = True
            before = lab.snapshot()
            if experiment == "E1_concurrency":
                model, n = config.rsplit("_n", 1)
                lab.execute(
                    "exam_server",
                    "python",
                    "experiments/e1_concurrency.py",
                    "--servers",
                    {"v1_threaded": "v1", "v2_pool": "v2", "v3_async": "v3"}[model],
                    "--sizes",
                    n,
                    "--seeds",
                    str(seed),
                    "--results",
                    lab.inside(lab.root / experiment),
                    "--no-process",
                    timeout=300,
                )
            else:
                suffix = "_v3" if config == "v3_async" else ""
                lab.execute(
                    "exam_server",
                    "python",
                    "experiments/e5_failures.py",
                    "--config",
                    f"experiments/configs/e5_failures{suffix}.yaml",
                    "--seed",
                    str(seed),
                    "--n-clients",
                    str(clients),
                    "--out",
                    lab.inside(lab.root),
                    timeout=600,
                )
            (folder / "counters.txt").write_text("BEFORE\n" + before + "\nAFTER\n" + lab.snapshot())
            lab.execute(
                "exam_server", "bash", "labnet/capture.sh", "stop",
                lab.inside(folder / "capture"), timeout=30,
            )
            capturing = False
            lab.release()
            record_run(folder, experiment, config, seed, "linux_lab", settings, identity)
            return
        lab.profiles(folder)
        (folder / "environment.txt").write_text(lab.snapshot())
        lab.server(folder, settings)
        started = True
        pid = json.loads((folder / "ready.json").read_text())["pid"]
        lab.execute(
            "exam_server",
            "bash",
            "labnet/capture.sh",
            "start",
            lab.inside(folder / "capture"),
            str(pid),
            "any",
            str(PORT),
            timeout=30,
        )
        capturing = True
        before = lab.snapshot()
        base = ["--host", SERVER, "--port", str(PORT), "--seed", str(seed)]
        procs = []
        if experiment == "E2_burst":
            procs.append(
                lab.client(
                    GROUPS["campus"],
                    "experiments/e2_burst.py",
                    base
                    + [
                        "--n-clients",
                        str(clients),
                        "--arrival-s",
                        str(settings["arrival_s"]),
                        "--backlog",
                        str(settings["backlog"]),
                        "--out",
                        lab.inside(folder),
                    ],
                    folder / "client.log",
                )
            )
        elif experiment == "E3_deadline_spike":
            import yaml

            cfg = {
                **settings,
                "experiment": experiment,
                "spike_s": 5,
                "arrival_s": 10,
                "saves_per_client": 3,
                "flush_mode": {"policy": settings["flush_mode"]},
            }
            (folder / "config.yaml").write_text(yaml.safe_dump(cfg))
            procs.append(
                lab.client(
                    GROUPS["campus"],
                    "experiments/e3_deadline_spike.py",
                    base
                    + [
                        "--config",
                        lab.inside(folder / "config.yaml"),
                        "--out",
                        lab.inside(lab.root),
                    ],
                    folder / "client.log",
                )
            )
        elif experiment == "E4_timewait":
            procs.append(
                lab.client(
                    GROUPS["campus"],
                    "experiments/e4_timewait.py",
                    base
                    + [
                        "--mode",
                        config,
                        "--n-clients",
                        "100",
                        "--reqs",
                        "30",
                        "--out",
                        lab.inside(folder),
                    ],
                    folder / "client.log",
                )
            )
        elif experiment == "E6_heterogeneous" and config.startswith("dead_peer"):
            from experiments.e6_heterogeneous import measure_server_dead_peer

            # The existing helper uses docker from PATH. The host runner supplies
            # the discovered CLI directory while preserving the rest of PATH.
            original_path = os.environ.get("PATH", "")
            os.environ["PATH"] = str(Path(lab.docker).parent) + os.pathsep + original_path
            try:
                result = measure_server_dead_peer(
                    lab.server_container, "exam_client_hostel", SERVER, PORT
                )
            finally:
                os.environ["PATH"] = original_path
            (folder / "summary.json").write_text(json.dumps(result, indent=2))
        elif experiment == "E6_heterogeneous":
            start = time.time() + 5
            for group, share in (("campus", 0.5), ("broadband", 0.3), ("mobile", 0.2)):
                procs.append(
                    lab.client(
                        GROUPS[group],
                        "experiments/e6_heterogeneous.py",
                        base
                        + [
                            "--group",
                            group,
                            "--clients",
                            str(round(clients * share)),
                            "--start-at",
                            str(start),
                            "--duration",
                            "20",
                            "--arrival-s",
                            "60",
                            "--out",
                            lab.inside(folder / group),
                        ],
                        folder / f"{group}.log",
                    )
                )
        elif experiment == "E7_security":
            security_run(lab, folder, config, base, procs, cleanup_commands)
        elif experiment == "E8_tcp_tuning":
            args = base + ["--label", config, "--clients", "20", "--out", lab.inside(folder)]
            if "small" in config:
                args += ["--rcvbuf", "16384"]
            if "slow" in config:
                args += ["--slow-delay-ms", "15"]
            group = "mobile" if config.startswith("mobile") else "campus"
            procs.append(
                lab.client(
                    GROUPS[group], "experiments/e8_tcp_tuning.py", args, folder / "client.log"
                )
            )
        lab.await_all(procs)
        if experiment == "E6_heterogeneous" and config == "mixed":
            groups = {g: json.loads((folder / g / "summary.json").read_text()) for g in GROUPS}
            (folder / "summary.json").write_text(
                json.dumps({"seed": seed, "groups": groups}, indent=2)
            )
        if experiment == "E7_security":
            legit = json.loads((folder / "legitimate" / "summary.json").read_text())
            (folder / "summary.json").write_text(
                json.dumps({"seed": seed, "defense": config, "legitimate": legit}, indent=2)
            )
        (folder / "counters.txt").write_text("BEFORE\n" + before + "\nAFTER\n" + lab.snapshot())
    finally:
        cleanup_errors = []
        for cmd in cleanup_commands:
            try:
                lab.execute("exam_attacker", *cmd)
            except Exception as exc:
                cleanup_errors.append(str(exc))
        if capturing:
            try:
                lab.execute(
                    "exam_server",
                    "bash",
                    "labnet/capture.sh",
                    "stop",
                    lab.inside(folder / "capture"),
                    timeout=30,
                )
            except Exception as exc:
                cleanup_errors.append(str(exc))
        if started:
            try:
                lab.stop(folder)
            except Exception as exc:
                cleanup_errors.append(str(exc))
        try:
            lab.release()
        except Exception as exc:
            cleanup_errors.append(str(exc))
        if cleanup_errors:
            raise RuntimeError("Run cleanup failed: " + "; ".join(cleanup_errors))
    if not (folder / "summary.json").is_file():
        raise RuntimeError(f"Run produced no summary: {folder}")
    record_run(folder, experiment, config, seed, "linux_lab", settings, identity)


def security_run(
    lab: Lab,
    folder: Path,
    config: str,
    base: list[str],
    procs: list[subprocess.Popen],
    cleanup: list[list[str]],
) -> None:
    for container in ("exam_attacker", GROUPS["campus"]):
        script = (
            "/usr/local/bin/preflight_isolation.sh"
            if container == "exam_attacker"
            else "labnet/preflight_isolation.sh"
        )
        lab.execute(container, "bash", script)
    if config.startswith("syn_cookies_"):
        # Suppress only the attacker's automatic RST replies for this fixed private
        # endpoint. Otherwise each SYN-ACK is reset and no half-open pressure exists.
        rule = [
            "OUTPUT",
            "-p",
            "tcp",
            "-d",
            SERVER,
            "--dport",
            str(PORT),
            "--tcp-flags",
            "RST",
            "RST",
            "-j",
            "DROP",
        ]
        lab.execute("exam_attacker", "iptables", "-A", *rule)
        cleanup.append(["iptables", "-D", *rule])
        # Bounded, fixed-target lab-only SYN stream; never --flood or a user URL.
        with (folder / "attack.log").open("w") as stream:
            procs.append(
                subprocess.Popen(
                    [
                        lab.docker,
                        "exec",
                        "exam_attacker",
                        "hping3",
                        "-S",
                        "-p",
                        str(PORT),
                        "-i",
                        "u10000",
                        "-c",
                        "1000",
                        SERVER,
                    ],
                    stdout=stream,
                    stderr=subprocess.STDOUT,
                )
            )
    elif config.startswith("slow_"):
        procs.append(
            lab.client(
                GROUPS["mobile"],
                "experiments/e7_security.py",
                base + ["--out", lab.inside(folder / "attack")],
                folder / "attack.log",
            )
        )
    elif config.startswith("nat_"):
        procs.append(
            lab.client(
                GROUPS["campus"],
                "experiments/security_traffic.py",
                [
                    "--port",
                    str(PORT),
                    "--duration",
                    "12",
                    "--out",
                    lab.inside(folder / "attack.json"),
                ],
                folder / "attack.log",
            )
        )
    procs.append(
        lab.client(
            GROUPS["campus"],
            "experiments/e6_heterogeneous.py",
            base
            + [
                "--group",
                "legitimate",
                "--clients",
                "100",
                "--duration",
                "12",
                "--out",
                lab.inside(folder / "legitimate"),
                "--start-at",
                str(time.time() + 3),
            ],
            folder / "legitimate.log",
        )
    )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--only", choices=["all", *matrix()], default="all")
    ap.add_argument("--root", type=Path, default=ROOT / "results/current")
    ap.add_argument("--seeds", nargs="+", type=int, default=[1, 2, 3, 4, 5])
    ap.add_argument("--clients", type=int, default=2000)
    ap.add_argument("--context", choices=["lab", "local"], default="lab")
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--configs", nargs="+", help="Run only these configuration names")
    ap.add_argument("--resume", action="store_true", help="Skip verified completed runs")
    ap.add_argument("--shuffle-seed", type=int, default=None,
                    help="Deterministically shuffle selected configuration/seed jobs")
    args = ap.parse_args()
    if args.context == "local":
        if args.only != "E3_deadline_spike":
            ap.error("Local mode supports E3 rehearsals only; full evidence requires the Linux lab")
        run_local_e3(args.root, args.seeds, args.clients)
        return
    lab = Lab(args.root)
    lab.shuffle_seed = args.shuffle_seed
    lab.prepare(not args.no_build)
    order = ["E3_deadline_spike", "E5_failures", "E7_security", "E6_heterogeneous",
             "E8_tcp_tuning", "E4_timewait", "E1_concurrency", "E2_burst"]
    jobs = [
        (experiment, config, seed)
        for experiment in order if args.only in {"all", experiment}
        for config in matrix()[experiment] if not args.configs or config in args.configs
        for seed in args.seeds
    ]
    if args.shuffle_seed is not None:
        random.Random(args.shuffle_seed).shuffle(jobs)
    write_json_atomic(lab.root / "schedule.json", {
        "shuffle_seed": args.shuffle_seed, "source": lab.identity,
        "jobs": [{"experiment": e, "config": c, "seed": s} for e, c, s in jobs],
    })
    for experiment, config, seed in jobs:
        folder = lab.root / experiment / config / str(seed)
        if args.resume and (folder / "run.json").exists():
            meta = json.loads((folder / "run.json").read_text())
            if meta["identity"]["source_sha256"] != lab.identity["source_sha256"]:
                raise RuntimeError(f"Cannot mix source versions: {folder}")
            errors = validate_suite(lab.root, (seed,), {experiment: [config]})
            if errors:
                raise RuntimeError("Cannot resume invalid evidence: " + "; ".join(errors))
            print(f"Verified existing {experiment}/{config}/{seed}", flush=True)
            continue
        if args.resume and folder.exists():
            archive = lab.root / "_incomplete" / str(time.time_ns()) / experiment / config
            archive.mkdir(parents=True)
            if not folder.resolve().is_relative_to(lab.root):
                raise RuntimeError("Incomplete run is outside the suite root")
            shutil.move(str(folder), str(archive / str(seed)))
        print(f"Running {experiment}/{config}/{seed}", flush=True)
        run_lab(lab, experiment, config, seed, args.clients)


if __name__ == "__main__":
    main()

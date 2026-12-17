"""Extract transport observations from the actual Linux packet and kernel artifacts."""

from __future__ import annotations

import json
import re
import socket
import struct
from pathlib import Path


def packets(path: Path) -> dict:
    result = {"packets": 0, "small_data_segments": 0, "pure_acks": 0,
              "zero_window_advertisements": 0,
              "encoded_window_min": None, "encoded_window_max": 0,
              "syn_retransmission_intervals_s": [], "link_type": None}
    seen = {}
    with path.open("rb") as stream:
        header = stream.read(24)
        if len(header) != 24:
            raise ValueError(f"Truncated pcap: {path}")
        formats = {b"\xd4\xc3\xb2\xa1": ("<", 1e6), b"\xa1\xb2\xc3\xd4": (">", 1e6),
                   b"\x4d\x3c\xb2\xa1": ("<", 1e9), b"\xa1\xb2\x3c\x4d": (">", 1e9)}
        endian, precision = formats[header[:4]]
        link = struct.unpack(endian + "I", header[20:24])[0]
        result["link_type"] = link
        while item := stream.read(16):
            if len(item) != 16:
                raise ValueError(f"Truncated packet header: {path}")
            seconds, fraction, length, _ = struct.unpack(endian + "IIII", item)
            data = stream.read(length)
            if len(data) != length:
                raise ValueError(f"Truncated packet body: {path}")
            result["packets"] += 1
            offset = {1: 14, 113: 16, 276: 20}.get(link)
            if offset is None or len(data) < offset + 40 or data[offset] >> 4 != 4:
                continue
            ip = data[offset:]
            ihl = (ip[0] & 15) * 4
            if ip[9] != 6 or len(ip) < ihl + 20:
                continue
            tcp = ip[ihl:]
            flags = tcp[13]
            if flags & 16 and not flags & 4:
                window = struct.unpack("!H", tcp[14:16])[0]
                if window == 0:
                    result["zero_window_advertisements"] += 1
                minimum = result["encoded_window_min"]
                result["encoded_window_min"] = window if minimum is None else min(minimum, window)
                result["encoded_window_max"] = max(result["encoded_window_max"], window)
            payload = struct.unpack("!H", ip[2:4])[0] - ihl - ((tcp[12] >> 4) * 4)
            if 0 < payload <= 256:
                result["small_data_segments"] += 1
            if payload == 0 and flags == 16:
                result["pure_acks"] += 1
            if flags & 2:
                flow = (socket.inet_ntoa(ip[12:16]), socket.inet_ntoa(ip[16:20]),
                        *struct.unpack("!HHI", tcp[:8]))
                timestamp = seconds + fraction / precision
                if flow in seen:
                    result["syn_retransmission_intervals_s"].append(
                        round(timestamp - seen[flow], 3)
                    )
                seen[flow] = timestamp
    return result


def analyze(root: Path, out: Path) -> dict:
    observations = {}
    for meta in sorted(root.glob("E*/*/*/run.json")):
        folder = meta.parent
        label = folder.relative_to(root).as_posix()
        capture = folder / "capture/capture.pcap"
        if not capture.exists():
            continue
        record = packets(capture)
        text = (folder / "counters.txt").read_text() if (folder / "counters.txt").exists() else ""
        before, _, after = text.partition("AFTER\n")

        def counters(value):
            return {name: int(number) for name, number in re.findall(
                r"^(Tcp(?:Ext)?\w+)\s+(\d+)", value, re.MULTILINE
            )}

        initial, final = counters(before), counters(after)
        record["counter_deltas"] = {name: value - initial.get(name, 0)
                                     for name, value in final.items()}
        ss = folder / "capture/ss_ti.log"
        if ss.exists() and ("E8_tcp_tuning" in label or "E6_heterogeneous/mixed" in label):
            lines = ss.read_text().splitlines()
            record["congestion_algorithms"] = sorted({
                line.split()[0] for line in lines if "cwnd:" in line and "rto:" in line
            })
            record["memory_samples"] = [line.strip() for line in lines if "skmem:" in line][:6]
            record["send_buffer_limits"] = sorted({
                int(value) for line in lines for value in re.findall(r"\btb(\d+)", line)
            })
            record["socket_samples"] = [
                line.strip() for line in lines
                if "cwnd:" in line and ("rto:" in line or "retrans:" in line)
            ][:6]
        observations[label] = record
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(observations, indent=2))
    return observations

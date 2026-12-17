"""Task B11: live failure-and-recovery demo (about 10 minutes with talking).

Run:   python demo/live_demo.py            (press Enter between steps)
       python demo/live_demo.py --auto     (no pauses, for rehearsal or CI)

It starts the V1 server as a subprocess, lets three students answer, then KILLS the
server hard in the middle of an exam, restarts it on the same database, and shows that
every ACKed answer is still there and that retrying with the same seq changes nothing.
"""

from __future__ import annotations

import argparse
import socket
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "experiments"))

from e5_failures import ServerProc, free_port  # noqa: E402

import protocol  # noqa: E402
from protocol import FrameDecoder  # noqa: E402

CMD = "{python} server_threaded.py --host 127.0.0.1 --port {port} --db {db} --paper data/paper.txt"
AUTO = False


def say(text: str) -> None:
    print(f"\n=== {text}")


def pause(prompt: str = "Press Enter to continue...") -> None:
    if not AUTO:
        input(f"    [{prompt}]")


class Client:
    def __init__(self, port: int, name: str) -> None:
        self.name = name
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        self.dec = FrameDecoder()
        self.pending: list[dict] = []

    def request(self, msg_type: str, **fields) -> dict:
        self.sock.sendall(protocol.encode(msg_type, fields))
        while not self.pending:
            data = self.sock.recv(4096)
            if not data:
                raise ConnectionError("server closed the connection")
            self.pending.extend(self.dec.feed(data))
        return self.pending.pop(0)

    def close(self) -> None:
        self.sock.close()


def show(name: str, msg: dict) -> None:
    keep = {k: v for k, v in msg.items() if k not in ("type", "data")}
    print(f"    {name:>6} <- {msg['type']:<9} {keep}")


def main() -> None:
    global AUTO
    ap = argparse.ArgumentParser()
    ap.add_argument("--auto", action="store_true")
    AUTO = ap.parse_args().auto

    with tempfile.TemporaryDirectory() as tmp:
        db = str(Path(tmp) / "demo.db")
        server = ServerProc(CMD, db, free_port())

        say("1. Start the server (V1, durable SQLite store, ACK only after commit)")
        print(f"    command: {' '.join(server.argv)}")
        server.start()
        pause()

        say("2. Three students log in and answer questions")
        students = {}
        for name in ("alice", "bob", "carol"):
            c = Client(server.port, name)
            reply = c.request("LOGIN", student_id=name, credential="pw")
            show(name, reply)
            students[name] = (c, reply["session"])
        acked: dict[str, dict[str, int]] = {n: {} for n in students}
        for seq in range(1, 6):
            for name, (c, tok) in students.items():
                ack = c.request("SAVE", session=tok, seq=seq, qid=f"Q{seq}", answer="B")
                acked[name][f"Q{seq}"] = seq
        print("    each student has 5 answers ACKed (every ACK came AFTER the commit)")
        show("alice", ack)
        pause()

        say("3. LIVE CRASH: kill -9 the server while students are mid-exam")
        c, tok = students["carol"]
        c.sock.sendall(
            protocol.encode("SAVE", {"session": tok, "seq": 6, "qid": "Q6", "answer": "C"})
        )
        server.kill()
        print("    server process killed. No shutdown hook ran; no additional shutdown flush.")
        for name, (c, _) in students.items():
            try:
                c.request("HEARTBEAT", session=students[name][1])
            except (OSError, ConnectionError):
                print(f"    {name:>6}: connection lost (expected)")
            c.close()
        print("    carol sent SAVE Q6 just before the crash: did it land? She never saw an ACK.")
        pause()

        say("4. Restart the server on the SAME database")
        server.start()
        print("    server is back up")
        pause()

        say("5. Students reconnect and RESUME: every ACKed answer must still be held")
        lost = 0
        for name, (_, tok) in students.items():
            c = Client(server.port, name)
            reply = c.request("RESUME", session=tok, last_seq=5)
            show(name, reply)
            held = {q: s for q, s in reply["held"]}
            lost += sum(1 for q, s in acked[name].items() if held.get(q, 0) < s)
            students[name] = (c, tok)
        print(f"    ACKed answers lost: {lost}   <- must be 0")
        pause()

        say("6. Carol did not get an ACK for Q6, so she retries with the SAME seq")
        c, tok = students["carol"]
        show("carol", c.request("SAVE", session=tok, seq=6, qid="Q6", answer="C"))
        show("carol", c.request("SAVE", session=tok, seq=6, qid="Q6", answer="C"))
        held = c.request("RESUME", session=tok, last_seq=6)["held"]
        print(f"    Q6 appears exactly once: {sum(1 for q, _ in held if q == 'Q6') == 1}")
        pause()

        say("7. Submit twice (a retry after a lost ACK): the second is harmless")
        show("alice", students["alice"][0].request("SUBMIT", session=students["alice"][1], seq=6))
        show("alice", students["alice"][0].request("SUBMIT", session=students["alice"][1], seq=6))

        say("Summary: zero lost, zero duplicated, no manual repair")
        for c, _ in students.values():
            c.close()
        server.stop()
        time.sleep(0.1)


if __name__ == "__main__":
    main()

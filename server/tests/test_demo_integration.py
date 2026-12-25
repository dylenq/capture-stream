"""Real-process checks: the actual script as a child, SIGTERM/SIGINT exit, ffmpeg missing, ffmpeg killed.

These are the only tests that wait in real time. They assert on observable outcomes inside bounded
polls (each with its own deadline), never on durations, and are exempt from the short-wait rule the
unit tests follow.

Python 3.11 against 3.12+: wait_closed() waits for open connections from 3.12 on (the exit test
guards that with a client that keeps pinging), and the child watcher differs (thread per child on
3.11, pidfd on Linux 3.12+), which only matters to the server process under test, not to this module.
Test C needs ffmpeg and skips when it is missing (CI installs it after the unit-test step).
"""
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from loader import ROOT, StrictTestCase

SERVER = ROOT / "server" / "capture-streamd.py"
PROBE = ROOT / "tools" / "probe.py"


def poll(cond, deadline, step=0.05):
    """Return cond()'s first truthy value, or None once deadline (seconds) passes."""
    end = time.monotonic() + deadline
    while True:
        value = cond()
        if value:
            return value
        if time.monotonic() >= end:
            return None
        time.sleep(step)


def free_ports():
    """A free TCP port on loopback and two free UDP ports (probe binds those on all interfaces)."""
    socks = [socket.socket(), socket.socket(type=socket.SOCK_DGRAM), socket.socket(type=socket.SOCK_DGRAM)]
    socks[0].bind(("127.0.0.1", 0))
    for s in socks[1:]:
        s.bind(("", 0))
    ports = [s.getsockname()[1] for s in socks]
    for s in socks:
        s.close()
    return ports


class ServerProcessCase(StrictTestCase):
    def start_server(self, env=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.control_port, self.video_port, self.audio_port = free_ports()
        config = self.tmp / "config.toml"
        config.write_text(f'listen = "127.0.0.1"\ncontrol_port = {self.control_port}\n')
        self.log_path = self.tmp / "server.log"
        with open(self.log_path, "wb") as log:
            self.proc = subprocess.Popen([sys.executable, str(SERVER), "--demo", "--config", str(config)],
                                         stdout=log, stderr=subprocess.STDOUT, env=env)
        self.addCleanup(self.reap)
        self.assertTrue(poll(lambda: "listening on" in self.log(), 15), "server never listened:\n" + self.log())
        return self.proc

    def log(self):
        return self.log_path.read_text(errors="replace") if self.log_path.exists() else ""

    def reap(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()

    def connect(self):
        sock = socket.create_connection(("127.0.0.1", self.control_port), timeout=10)
        self.addCleanup(sock.close)
        return Lines(sock)


class Lines:
    """A control connection read one JSON line at a time with a bounded wait."""

    def __init__(self, sock):
        self.sock = sock
        self.buf = b""

    def send(self, obj):
        self.sock.sendall(json.dumps(obj).encode() + b"\n")

    def recv(self, deadline=10):
        end = time.monotonic() + deadline
        while b"\n" not in self.buf:
            left = end - time.monotonic()
            if left <= 0:
                raise AssertionError("no reply within the deadline")
            self.sock.settimeout(left)
            data = self.sock.recv(65536)
            if not data:
                return None
            self.buf += data
        line, self.buf = self.buf.split(b"\n", 1)
        return json.loads(line)


class SignalExitTest(ServerProcessCase):
    """A) SIGTERM and SIGINT end the process with status 0 even while a client keeps pinging."""

    def check_signal(self, sig):
        proc = self.start_server()
        client = self.connect()
        for _ in range(3):
            client.send({"type": "ping", "t": 1})
            self.assertEqual(client.recv(5)["type"], "pong")
        proc.send_signal(sig)
        end = time.monotonic() + 10
        while proc.poll() is None and time.monotonic() < end:
            try:
                client.send({"type": "ping", "t": 1})
            except OSError:
                break  # the server already closed the connection
            time.sleep(0.2)
        self.assertEqual(poll(lambda: proc.poll() is not None, 5), True, "server did not exit")
        self.assertEqual(proc.returncode, 0, self.log())
        self.assertIn("shutting down", self.log())

    def test_sigterm_with_a_pinging_client(self):
        self.check_signal(signal.SIGTERM)

    def test_sigint_with_a_pinging_client(self):
        self.check_signal(signal.SIGINT)


class FfmpegMissingTest(ServerProcessCase):
    """B) With ffmpeg absent the client gets a fatal error, not a hang."""

    def test_hello_gets_fatal_error_and_connection_stays_open(self):
        empty = self.enterContext(tempfile.TemporaryDirectory())
        proc = self.start_server(env={"PATH": empty})
        client = self.connect()
        client.send({"type": "hello", "mode": "720p60"})
        reply = client.recv(10)
        self.assertEqual(reply["type"], "error", reply)
        self.assertIs(reply["fatal"], True)
        self.assertTrue(reply["message"].startswith("couldn't start ffmpeg: "), reply)
        client.send({"type": "ping", "t": 1})
        self.assertEqual(client.recv(5)["type"], "pong")
        proc.send_signal(signal.SIGTERM)
        self.assertTrue(poll(lambda: proc.poll() is not None, 10))
        self.assertEqual(proc.returncode, 0, self.log())


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is not installed")
class FfmpegRestartTest(ServerProcessCase):
    """C) SIGKILL of the demo ffmpeg mid-stream: frames resume with no new hello."""

    def children(self, pid):
        out = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout
        return [int(x) for x in out.split()]

    def test_killed_ffmpeg_is_restarted_and_probe_keeps_receiving(self):
        proc = self.start_server()
        probe = subprocess.Popen([sys.executable, str(PROBE), "127.0.0.1", "--port", str(self.control_port),
                                  "--video-port", str(self.video_port), "--audio-port", str(self.audio_port),
                                  "--mode", "720p60", "--seconds", "9"],
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(lambda: probe.poll() is None and probe.kill())
        self.addCleanup(probe.stdout.close)
        child = poll(lambda: self.children(proc.pid), 10)
        self.assertTrue(child, "the server never started an ffmpeg\n" + self.log())
        time.sleep(1.5)  # let some frames arrive first; the count below only needs "more than before the kill"
        os.kill(child[0], signal.SIGKILL)
        out, _ = probe.communicate(timeout=30)
        self.assertEqual(probe.returncode, 0, out + self.log())
        messages = next(line for line in out.splitlines() if line.startswith("messages:"))
        self.assertIn("capture restarted", messages)
        frames = int(out.split("video: ")[1].split(" ")[0])
        self.assertGreaterEqual(frames, 200, out)  # about 90 arrive before the kill; 200 proves they resumed
        proc.send_signal(signal.SIGTERM)
        self.assertTrue(poll(lambda: proc.poll() is not None, 10), "server did not exit")
        self.assertEqual(proc.returncode, 0, self.log())
        self.assertEqual(self.children(proc.pid), [])


if __name__ == "__main__":
    unittest.main()

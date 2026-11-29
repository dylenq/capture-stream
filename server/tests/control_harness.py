"""Shared fixtures for the control-protocol tests: a fake streamer, a real Server on loopback, a client.

Also holds the stand-in ffmpeg script and the descriptor listing used by the real-child tests.
"""
import asyncio
import gc
import json
import os
import sys
import threading
import time
from unittest import mock

from loader import AsyncStrictTestCase, load_module

srv = load_module("capture_streamd_control", "server/capture-streamd.py")

STAND_IN = f"""#!{sys.executable}
import os, sys, time
mode = os.environ.get("FAKE_MODE", "run")
if mode == "exit":
    sys.stderr.write("fake ffmpeg: boom\\n")
    sys.exit(1)
if mode == "silent-exit":
    sys.exit(1)
audio_fd = int(sys.argv[-1].split(":")[1])
sys.stderr.write("fake ffmpeg: started\\n")
sys.stderr.flush()
if mode == "big":  # 20 KB frames (15 datagrams), so a paced frame takes real time to send
    frame = b"\\xff\\xd8\\xff" + b"\\1" * 20000 + b"\\xff\\xd9"
    while True:
        os.write(audio_fd, b"\\0" * 960)
        os.write(1, frame)
        time.sleep(0.01)
if mode == "one":  # a single 20 KB frame, then silence until killed
    os.write(1, b"\\xff\\xd8\\xff" + b"\\1" * 20000 + b"\\xff\\xd9")
    time.sleep(60)
if mode == "die-mid-frame":  # three whole frames, the last with half of a fourth right behind it, then death
    frame = b"\\xff\\xd8\\xff" + b"\\1" * 20000 + b"\\xff\\xd9"
    for _ in range(2):
        os.write(1, frame)
        time.sleep(0.01)
    os.write(1, frame + frame[:10000])
    sys.stderr.write("fake ffmpeg: died\\n")
    sys.exit(1)
while True:
    os.write(audio_fd, b"\\0" * 960)
    os.write(1, b"\\xff\\xd8\\xff" + b"\\1" * 100 + b"\\xff\\xd9")
    time.sleep(0.01)
"""


def fd_listing():
    """Open descriptors of this process (macOS has /dev/fd, Linux /proc/self/fd)."""
    gc.collect()
    path = "/dev/fd" if os.path.isdir("/dev/fd") else "/proc/self/fd"
    return sorted(os.listdir(path))


async def fd_settled(before, timeout=2.0):
    """Wait for the descriptor listing to return to `before`; asyncio closes transports a loop
    iteration or two after close() is called. Returns "" once it matches, else what is still open."""
    deadline = time.monotonic() + timeout
    while True:
        now = fd_listing()
        if now == before:
            return ""
        if time.monotonic() > deadline:
            extra = sorted(set(now) - set(before))
            where = []
            for fd in extra:
                try:
                    where.append(f"{fd} -> {os.readlink(f'/proc/self/fd/{fd}')}")
                except OSError:
                    where.append(fd)
            return f"still open: {where}; closed since: {sorted(set(before) - set(now))}"
        await asyncio.sleep(0.01)


class FakeStreamer:
    """Stands in for Streamer: start can be gated or made to fail, crash() simulates ffmpeg dying."""

    last_frame_time = 0.0

    def __init__(self, factory, counters):
        self.factory = factory
        self.counters = counters
        self.exited = threading.Event()
        self.begun = threading.Event()
        self.start_calls = self.stop_calls = 0
        self.stderr = factory.stderr
        self.gate = factory.gates.pop(0) if factory.gates else None
        self.started_at = time.monotonic()

    def start(self):
        self.start_calls += 1
        self.begun.set()
        if self.gate:
            self.gate.wait(5)
        if self.factory.fail_next:
            self.factory.fail_next -= 1
            self.stop_calls += 1  # like Streamer.start, a failed start cleans up after itself
            raise FileNotFoundError("ffmpeg")

    def stop(self):
        self.stop_calls += 1
        self.exited.set()

    def wait_exit(self):
        self.exited.wait()
        return 0

    def alive(self):
        return not self.exited.is_set()

    def last_stderr(self):
        return self.stderr

    def crash(self):
        self.exited.set()


class Factory:
    def __init__(self):
        self.made = []
        self.gates = []  # one threading.Event per upcoming streamer; its start waits for it
        self.fail_next = 0
        self.stderr = "Error opening input files: No such file or directory"

    def __call__(self, config, mode, ip, video_port, audio_port, counters):
        s = FakeStreamer(self, counters)
        s.args = (mode, ip, video_port, audio_port)
        self.made.append(s)
        return s

    def live(self):
        return [s for s in self.made if s.start_calls and s.stop_calls < s.start_calls]


class Client:
    def __init__(self, reader, writer):
        self.r, self.w = reader, writer

    async def send(self, obj):
        await self.raw(json.dumps(obj).encode() + b"\n")

    async def raw(self, data):
        self.w.write(data)
        await self.w.drain()

    async def recv(self, timeout=2):
        line = await asyncio.wait_for(self.r.readline(), timeout)
        return json.loads(line) if line else None

    async def close(self):
        self.w.close()
        try:
            await self.w.wait_closed()
        except OSError:
            pass


class ControlTest(AsyncStrictTestCase):
    """A real Server on 127.0.0.1 with a fake streamer factory and a recording run_hook."""

    streamer_factory = Factory

    async def asyncSetUp(self):
        self.factory = self.streamer_factory()
        self.hooks = []
        self.server = srv.Server(dict(srv.DEFAULT_CONFIG, source="demo"))
        self.server.streamer_factory = self.factory

        async def hook(name):
            self.hooks.append(name)

        self.server.run_hook = hook
        self.tcp = await asyncio.start_server(self.server.handle, "127.0.0.1", 0)
        self.port = self.tcp.sockets[0].getsockname()[1]
        self.clients = []
        for p in (mock.patch.object(srv, "PING_TIMEOUT", 5.0),
                  mock.patch.object(srv, "RESTART_DELAYS", (0.0, 0.0, 0.0))):
            p.start()
            self.addCleanup(p.stop)

    async def asyncTearDown(self):
        # Order matters: a supervisor blocked in to_thread would hang loop teardown on 3.11.
        for c in self.clients:
            await c.close()
        await self.server.shutdown()
        self.tcp.close()
        await self.tcp.wait_closed()
        for s in self.factory.made:
            s.exited.set()
            if s.gate:
                s.gate.set()

    async def connect(self):
        c = Client(*await asyncio.open_connection("127.0.0.1", self.port))
        self.clients.append(c)
        return c

    async def hello(self, client, **fields):
        await client.send({"type": "hello", **fields})
        return await client.recv()

    async def session_stopped(self, what="the session to stop"):
        """Wait until the session is gone and its stop has finished. The session is cleared at the
        start of a stop; the streamer stop and post_stop follow while the lock is still held."""
        await self.eventually(lambda: self.server.session is None and not self.server.lock.locked(), what)

    async def eventually(self, cond, what="condition"):
        for _ in range(400):
            if cond():
                return
            await asyncio.sleep(0.005)
        self.fail("timed out waiting for " + what)

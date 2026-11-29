"""Shutdown while a start is in flight (WR-08): refuse at once, and a second signal forces exit."""
import asyncio
import os
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from control_harness import ControlTest
from test_demo_integration import SERVER, Lines, ServerProcessCase, free_ports, poll


class ShutdownDuringStartTest(ControlTest):
    async def test_closing_is_set_before_the_lock_is_free(self):
        gate = threading.Event()
        self.factory.gates.append(gate)
        c = await self.connect()
        await c.send({"type": "hello"})
        await self.eventually(lambda: self.factory.made and self.factory.made[0].begun.is_set(), "start")
        shutting = asyncio.ensure_future(self.server.shutdown())
        await self.eventually(lambda: self.server.closing, "closing set while the start holds the lock")
        self.assertFalse(shutting.done())
        late = await self.connect()
        await late.send({"type": "hello"})
        gate.set()
        await asyncio.wait_for(shutting, 5)
        await asyncio.sleep(0.05)
        self.assertEqual(len(self.factory.made), 1)  # the late hello never started a streamer
        self.assertEqual(len(self.factory.live()), 0)

    async def test_start_pending_in_pre_start_is_refused_when_the_hook_returns(self):
        release = asyncio.Event()

        async def hook(name):
            self.hooks.append(name)
            if name == "pre_start":
                await release.wait()

        self.server.run_hook = hook
        c = await self.connect()
        await c.send({"type": "hello"})
        await self.eventually(lambda: self.hooks == ["pre_start"], "pre_start running")
        shutting = asyncio.ensure_future(self.server.shutdown())
        await self.eventually(lambda: self.server.closing, "closing")
        release.set()
        reply = await c.recv()
        self.assertEqual((reply["message"], reply["fatal"]), ("server is shutting down", True))
        await asyncio.wait_for(shutting, 5)
        self.assertEqual(self.factory.made, [])  # no ffmpeg was ever started
        self.assertEqual(self.hooks, ["pre_start", "post_stop"])
        self.assertIsNone(self.server.session)


class SecondSignalTest(ServerProcessCase):
    def test_second_sigterm_while_shutting_down_exits_with_status_1(self):
        marker, pidfile = self.start_slow_hook()
        client = self.connect()
        client.send({"type": "hello"})
        self.assertTrue(poll(pidfile.exists, 10), "pre_start never ran:\n" + self.log())
        pid = int(pidfile.read_text())
        self.addCleanup(self.kill_quietly, pid)
        self.proc.send_signal(signal.SIGTERM)
        self.assertTrue(poll(lambda: "shutting down" in self.log(), 10), self.log())
        self.assertIsNone(self.proc.poll())  # the first signal waits for the hook
        self.proc.send_signal(signal.SIGTERM)
        self.assertTrue(poll(lambda: self.proc.poll() is not None, 10), "second signal did nothing")
        self.assertEqual(self.proc.returncode, 1, self.log())

    def kill_quietly(self, pid):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def start_slow_hook(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        hook_dir = Path(tmp.name)
        pidfile = hook_dir / "hook.pid"
        self.control_port, self.video_port, self.audio_port = free_ports()
        config = hook_dir / "config.toml"
        config.write_text(f'listen = "127.0.0.1"\ncontrol_port = {self.control_port}\n'
                          f"pre_start = \"echo $$ > '{pidfile}'; exec sleep 30\"\n")
        self.log_path = hook_dir / "server.log"
        with open(self.log_path, "wb") as log:
            self.proc = subprocess.Popen([sys.executable, str(SERVER), "--demo", "--config", str(config)],
                                         stdout=log, stderr=subprocess.STDOUT)
        self.addCleanup(self.reap)
        self.assertTrue(poll(lambda: "listening on" in self.log(), 15), self.log())
        return hook_dir, pidfile


if __name__ == "__main__":
    unittest.main()

"""A child that cannot be killed must never block the server for good (CR-03): after SIGKILL the wait
is bounded, an error names the pid, and the caller carries on so the transition lock is released."""
import asyncio
import signal
import subprocess
import unittest
from unittest import mock

from loader import StrictTestCase, load_module

srv = load_module("capture_streamd_killwait", "server/capture-streamd.py")


class StuckProcess:
    """A Popen stand-in that never exits. An unbounded wait is a test failure, not a hang."""

    pid = 424242
    returncode = None

    def __init__(self):
        self.waits = []

    def poll(self):
        return None

    def wait(self, timeout=None):
        self.waits.append(timeout)
        if timeout is None:
            raise AssertionError("wait() without a timeout")
        raise subprocess.TimeoutExpired("ffmpeg", timeout)


class TerminateTest(StrictTestCase):
    def test_unkillable_ffmpeg_is_abandoned_with_an_error_naming_the_pid(self):
        streamer = srv.Streamer(dict(srv.DEFAULT_CONFIG, source="demo"), {"width": 640, "height": 480, "fps": 30},
                                "127.0.0.1", 47101, 47102)
        self.addCleanup(streamer.sock.close)
        streamer.proc = StuckProcess()
        with mock.patch.object(srv.os, "killpg") as killpg, mock.patch.object(srv, "KILL_WAIT", 0.01), \
                self.assertLogs(srv.log, "ERROR") as logs:
            streamer._terminate()
        self.assertEqual([c.args[1] for c in killpg.call_args_list], [signal.SIGTERM, signal.SIGKILL])
        self.assertEqual(streamer.proc.waits[-1], 0.01)
        self.assertTrue(any("424242" in line for line in logs.output), logs.output)


class HangingProc:
    pid = 424243
    returncode = None

    async def wait(self):
        await asyncio.Event().wait()


class HookKillTest(StrictTestCase):
    def test_unkillable_hook_is_abandoned_with_an_error_naming_the_pid(self):
        server = srv.Server(dict(srv.DEFAULT_CONFIG, pre_start="whatever"))

        async def spawn(*args, **kwargs):
            return HangingProc()

        async def run():
            return await asyncio.wait_for(server.run_hook("pre_start"), 2)

        with mock.patch.object(asyncio, "create_subprocess_shell", spawn), \
                mock.patch.object(srv.os, "killpg") as killpg, mock.patch.object(srv, "HOOK_TIMEOUT", 0.02), \
                mock.patch.object(srv, "KILL_WAIT", 0.02), self.assertLogs(srv.log, "WARNING") as logs:
            result = asyncio.run(run())
        self.assertIsNone(result)
        killpg.assert_called_once_with(424243, signal.SIGKILL)
        self.assertTrue(any("424243" in line and line.startswith("ERROR") for line in logs.output), logs.output)


if __name__ == "__main__":
    unittest.main()

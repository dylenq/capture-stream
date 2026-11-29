"""Server.run_hook: a hung hook dies with its children; a failing hook never raises."""
import asyncio
import os
import tempfile
import time
from pathlib import Path
from unittest import mock

from loader import StrictTestCase, load_module

srv = load_module("capture_streamd_hooks", "server/capture-streamd.py")


def run_hook(command):
    server = srv.Server(dict(srv.DEFAULT_CONFIG, pre_start=command))
    return asyncio.run(server.run_hook("pre_start"))


class HookTest(StrictTestCase):
    def test_timed_out_hook_is_killed_with_its_children(self):
        with tempfile.TemporaryDirectory() as tmp:
            pidfile = Path(tmp) / "pid"
            command = f"sleep 30 & echo $! > '{pidfile}'; wait"
            with mock.patch.object(srv, "HOOK_TIMEOUT", 0.3), self.assertLogs(srv.log, "WARNING") as logs:
                self.assertIsNone(run_hook(command))
            self.assertTrue(any("timed out" in m for m in logs.output))
            pid = int(pidfile.read_text())
            for _ in range(400):
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.005)
            else:
                os.kill(pid, 9)
                self.fail("background child of the hook survived")
        with self.assertRaises(ChildProcessError):
            os.waitpid(-1, os.WNOHANG)

    def test_failing_hook_returns_status_and_warns(self):
        with self.assertLogs(srv.log, "WARNING") as logs:
            self.assertEqual(run_hook("exit 3"), 3)
        self.assertTrue(any("status 3" in m for m in logs.output))

    def test_succeeding_hook_returns_zero(self):
        self.assertEqual(run_hook("true"), 0)

    def test_empty_or_missing_hook_starts_nothing(self):
        with mock.patch.object(asyncio, "create_subprocess_shell") as spawn:
            self.assertIsNone(run_hook(""))
            server = srv.Server(dict(srv.DEFAULT_CONFIG))
            self.assertIsNone(asyncio.run(server.run_hook("post_stop")))
            spawn.assert_not_called()

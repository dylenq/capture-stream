"""Streamer lifecycle against a real child process: descriptors, zombies, stderr, thread-start failure.

The child is a stand-in script (the test interpreter), so neither ffmpeg nor a capture card is needed.
"""
import gc
import os
import socket
import stat
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from loader import StrictTestCase, load_module

srv = load_module("capture_streamd_child", "server/capture-streamd.py")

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
while True:
    os.write(audio_fd, b"\\0" * 960)
    os.write(1, b"\\xff\\xd8\\xff" + b"\\1" * 100 + b"\\xff\\xd9")
    time.sleep(0.01)
"""


def fd_listing():
    gc.collect()
    return sorted(os.listdir("/dev/fd"))


class ChildCase(StrictTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.script = Path(tmp.name) / "fake-ffmpeg"
        with open(self.script, "w") as f:
            f.write(STAND_IN)
        self.script.chmod(self.script.stat().st_mode | stat.S_IXUSR)
        self.rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(self.rx.close)
        self.rx.bind(("127.0.0.1", 0))
        self.port = self.rx.getsockname()[1]

    def use_stand_in(self, mode="run"):
        p = mock.patch.object(srv, "FFMPEG", str(self.script))
        p.start()
        self.addCleanup(p.stop)
        e = mock.patch.dict(os.environ, {"FAKE_MODE": mode})
        e.start()
        self.addCleanup(e.stop)

    def make(self):
        mode = srv.DEFAULT_CONFIG["modes"]["720p60"]
        return srv.Streamer(dict(srv.DEFAULT_CONFIG, source="demo"), mode, "127.0.0.1", self.port, self.port)

    def assert_no_child(self):
        with self.assertRaises(ChildProcessError):
            os.waitpid(-1, os.WNOHANG)


class FailedStartTest(ChildCase):
    def test_missing_binary_ten_times_leaks_nothing(self):
        p = mock.patch.object(srv, "FFMPEG", "/nonexistent/ffmpeg")
        p.start()
        self.addCleanup(p.stop)
        before = fd_listing()
        for _ in range(10):
            s = self.make()
            with self.assertRaises(FileNotFoundError):
                s.start()
            self.assertEqual(s.sock.fileno(), -1)
        self.assertEqual(fd_listing(), before)
        self.assert_no_child()

    def test_thread_start_failure_releases_everything(self):
        self.use_stand_in()
        real_start = threading.Thread.start
        calls = []

        def flaky(thread):
            calls.append(thread)
            if len(calls) == 2:
                raise RuntimeError("can't start new thread")
            real_start(thread)

        before = fd_listing()
        s = self.make()
        with mock.patch.object(threading.Thread, "start", flaky):
            with self.assertRaises(RuntimeError):
                s.start()
        self.assertFalse(calls[0].is_alive())
        self.assertEqual(fd_listing(), before)
        self.assert_no_child()


class LifecycleTest(ChildCase):
    def test_exit_reports_last_stderr_line(self):
        self.use_stand_in("exit")
        before = fd_listing()
        s = self.make()
        s.start()
        self.assertEqual(s.wait_exit(), 1)
        self.assertEqual(s.last_stderr(), "fake ffmpeg: boom")
        s.stop()
        self.assertEqual(fd_listing(), before)

    def test_silent_exit_gives_empty_reason(self):
        self.use_stand_in("silent-exit")
        s = self.make()
        s.start()
        s.wait_exit()
        self.assertEqual(s.last_stderr(), "")
        self.assertEqual(srv.with_reason("ffmpeg exited", s.last_stderr()), "ffmpeg exited")
        s.stop()

    def test_ten_start_stop_cycles_leave_nothing(self):
        self.use_stand_in()
        threads_before = set(threading.enumerate())
        before = fd_listing()
        for _ in range(10):
            s = self.make()
            s.start()
            self.assertTrue(s.alive())
            s.stop()
            self.assertFalse(any(t.is_alive() for t in s.threads))
        self.assertEqual(fd_listing(), before)
        self.assertEqual(set(threading.enumerate()), threads_before)
        self.assert_no_child()

    def test_running_streamer_sends_packets(self):
        self.use_stand_in()
        self.rx.settimeout(5)
        s = self.make()
        s.start()
        try:
            self.assertTrue(self.rx.recv(2048))
        finally:
            s.stop()

    def test_stop_twice_and_never_started(self):
        self.use_stand_in()
        s = self.make()
        s.start()
        s.stop()
        s.stop()
        self.assertEqual(s.sock.fileno(), -1)
        idle = self.make()
        idle.stop()
        self.assertEqual(idle.sock.fileno(), -1)


class WithReasonTest(unittest.TestCase):
    def test_colon_only_with_a_reason(self):
        self.assertEqual(srv.with_reason("capture restarted", ""), "capture restarted")
        self.assertEqual(srv.with_reason("ffmpeg exited", "boom"), "ffmpeg exited: boom")


if __name__ == "__main__":
    unittest.main()

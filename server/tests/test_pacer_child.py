"""The pacer against a real child process: stop mid-frame, failed start, send errors, restart.

The child is the stand-in script (the test interpreter), so no ffmpeg or capture card is needed.
Every port comes from the OS, and nothing here asserts on how long anything took.
"""
import asyncio
import os
import socket
import stat
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from control_harness import STAND_IN, Client, fd_listing, fd_settled, srv
from loader import AsyncStrictTestCase, StrictTestCase

SLOW_MODE = {"width": 1280, "height": 720, "fps": 1}  # a 1 s frame interval


def write_stand_in(case):
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    script = Path(tmp.name) / "fake-ffmpeg"
    with open(script, "w") as f:
        f.write(STAND_IN)
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


def use_stand_in(case, script, mode):
    for p in (mock.patch.object(srv, "FFMPEG", str(script)), mock.patch.dict(os.environ, {"FAKE_MODE": mode})):
        p.start()
        case.addCleanup(p.stop)


def assert_no_child(case):
    with case.assertRaises(ChildProcessError):
        os.waitpid(-1, os.WNOHANG)


class PacerChildCase(StrictTestCase):
    def setUp(self):
        self.script = write_stand_in(self)
        self.rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(self.rx.close)
        self.rx.bind(("127.0.0.1", 0))
        self.port = self.rx.getsockname()[1]

    def make(self, mode=None, **config):
        config = {**srv.DEFAULT_CONFIG, "source": "demo", "pace": True, **config}
        return srv.Streamer(config, mode or config["modes"]["720p60"], "127.0.0.1", self.port, self.port)

    def poll(self, condition, what="the condition"):
        for _ in range(1000):
            if condition():
                return
            time.sleep(0.005)
        self.fail("timed out waiting for " + what)

    def drain(self):
        self.rx.setblocking(False)
        got = []
        try:
            while True:
                got.append(self.rx.recv(2048))
        except BlockingIOError:
            pass
        return got


class StopTest(PacerChildCase):
    def test_stop_with_the_pacer_mid_frame_and_a_frame_waiting(self):
        self.use_one_frame_child()
        before = fd_listing()
        threads_before = set(threading.enumerate())
        frame = srv.SOI + b"\x01" * 20000 + srv.EOI
        for i in range(30):
            with self.subTest(round=i):
                self.drain()
                # 1 fps with pace_fraction 0.9 and pace_burst 1: group 1 is 64 ms after group 0.
                s = self.make(SLOW_MODE, pace_fraction=0.9, pace_burst=1)
                entered = threading.Event()

                def sleep(seconds, s=s, entered=entered):
                    entered.set()
                    s.stopping.wait(10)  # only stop ends it, so the state below is held, not raced

                s.pace_sleep = sleep
                s.start()
                self.assertTrue(entered.wait(5))  # group 0 is out and the pacer sleeps for group 1
                s.slot.put((99, 1, frame))
                self.assertTrue(s.slot.pending)
                s.stop()
                self.assertFalse(any(t.is_alive() for t in s.threads))
                self.assertEqual(s.sock.fileno(), -1)
                self.assertFalse(s.slot.pending)  # the waiting frame was discarded
                self.assertEqual((s.frames_sent, s.slot.dropped), (0, 0))  # cut off mid-frame: neither
                sent = self.drain()
                self.assertEqual(len(sent), 1)  # group 0 only
                self.assertEqual(sent[0][:2], b"CV")
        self.assertEqual(fd_listing(), before)
        self.assertEqual(set(threading.enumerate()), threads_before)
        assert_no_child(self)

    def use_one_frame_child(self):
        use_stand_in(self, self.script, "one")

    def test_stop_when_the_slot_is_empty_and_the_pacer_blocked_in_take(self):
        use_stand_in(self, self.script, "run")  # 100-byte frames: one datagram each, nothing to pace
        before = fd_listing()
        threads_before = set(threading.enumerate())
        s = self.make()
        s.start()
        self.poll(lambda: s.frames_sent >= 2, "two frames")
        s.stop()
        self.assertFalse(any(t.is_alive() for t in s.threads))
        self.assertEqual(s.sock.fileno(), -1)
        self.assertEqual(fd_listing(), before)
        self.assertEqual(set(threading.enumerate()), threads_before)
        assert_no_child(self)


class StartTest(PacerChildCase):
    def test_a_fourth_thread_start_failure_after_the_pacer_started_releases_everything(self):
        use_stand_in(self, self.script, "run")
        real_start = threading.Thread.start
        calls = []

        def flaky(thread):
            calls.append(thread)
            if len(calls) == 4:  # video, audio, stderr, then the pacer
                raise RuntimeError("can't start new thread")
            real_start(thread)

        before = fd_listing()
        s = self.make()
        with mock.patch.object(threading.Thread, "start", flaky):
            with self.assertRaises(RuntimeError):
                s.start()
        self.assertEqual(len(calls), 4)
        self.assertFalse(any(t.is_alive() for t in calls[:3]))
        self.assertEqual(s.sock.fileno(), -1)
        self.assertFalse(s.slot.pending)
        self.assertEqual(fd_listing(), before)
        assert_no_child(self)

    def test_pace_false_starts_no_pacer_thread(self):
        use_stand_in(self, self.script, "run")
        self.rx.settimeout(5)
        before = fd_listing()
        s = self.make(pace=False)
        s.start()
        try:
            self.assertEqual(len(s.threads), 3)
            self.assertTrue(self.rx.recv(2048))
            self.poll(lambda: s.frames_sent >= 2, "two frames")
        finally:
            s.stop()
        self.assertEqual(s.slot.dropped, 0)
        self.assertEqual(fd_listing(), before)
        assert_no_child(self)

    def test_pace_true_starts_a_pacer_thread(self):
        use_stand_in(self, self.script, "run")
        s = self.make()
        s.start()
        try:
            self.assertEqual(len(s.threads), 4)
        finally:
            s.stop()


class SendErrorTest(PacerChildCase):
    def test_a_send_error_in_the_pacer_with_a_real_child_costs_one_frame_and_no_thread(self):
        use_stand_in(self, self.script, "big")
        before = fd_listing()
        threads_before = set(threading.enumerate())
        s = self.make()
        real = s.sock

        class Failing:
            def __init__(self):
                self.calls = 0

            def sendmsg(self, buffers, ancdata, flags, addr):
                self.calls += 1
                if self.calls == 3:
                    raise OSError("send failed on purpose")
                return real.sendmsg(buffers, ancdata, flags, addr)

            def __getattr__(self, name):
                return getattr(real, name)

        s.sock = Failing()
        with self.assertLogs(srv.log, "WARNING") as logs:
            s.start()
            try:
                self.poll(lambda: s.frames_sent >= 3, "three frames after the error")
            finally:
                s.stop()
        self.assertEqual(sum("video send failed" in m for m in logs.output), 1)
        self.assertFalse(any(t.is_alive() for t in s.threads))
        self.assertEqual(fd_listing(), before)
        self.assertEqual(set(threading.enumerate()), threads_before)
        assert_no_child(self)


class PacerFailureTest(PacerChildCase):
    """An exception that ends the pacer must not leave ffmpeg running with no one to send its frames."""

    def bare(self):
        """A streamer that is never started, with only its socket to close."""
        s = self.make()
        self.addCleanup(s.sock.close)
        return s

    def raising_clock(self, s):
        def clock():
            raise RuntimeError("pacer bug on purpose")

        s.clock = clock

    def test_a_pacer_exception_ends_ffmpeg_logs_once_and_leaves_no_thread_running(self):
        use_stand_in(self, self.script, "run")
        before = fd_listing()
        threads_before = set(threading.enumerate())
        s = self.make()
        self.raising_clock(s)
        with self.assertLogs(srv.log, "WARNING") as logs:
            s.start()
            try:
                self.poll(lambda: s.proc.poll() is not None, "ffmpeg to be ended by the failed pacer")
                self.poll(lambda: not any(t.is_alive() for t in s.threads), "every streamer thread to end")
            finally:
                s.stop()
        failures = [r for r in logs.records if "video pacer failed" in r.getMessage()]
        self.assertEqual(len(failures), 1)
        self.assertIsNotNone(failures[0].exc_info)  # with its traceback
        self.assertEqual(failures[0].exc_info[0], RuntimeError)
        self.assertLess(s.proc.returncode, 0)  # killed by a signal, not a normal exit
        self.assertEqual(s.sock.fileno(), -1)
        self.assertEqual(fd_listing(), before)
        self.assertEqual(set(threading.enumerate()), threads_before)
        assert_no_child(self)

    def test_a_pacer_exception_during_a_stop_does_not_kill_anything(self):
        s = self.bare()
        s.proc = mock.Mock()
        s.proc.poll.return_value = None

        def clock():
            s.stopping.set()  # the stop began first: _release is already ending ffmpeg
            raise RuntimeError("late")

        s.clock = clock
        s.slot.put((1, 7, srv.SOI + b"\x01" * 100 + srv.EOI))
        with mock.patch.object(os, "killpg") as killpg, self.assertLogs(srv.log, "ERROR"):
            s._pace_loop()
        killpg.assert_not_called()

    def test_a_pacer_exception_after_ffmpeg_was_reaped_signals_no_one(self):
        s = self.bare()
        s.proc = mock.Mock()
        s.proc.poll.return_value = 0  # reaped: the pid could be anyone's now
        self.raising_clock(s)
        s.slot.put((1, 7, srv.SOI + b"\x01" * 100 + srv.EOI))
        with mock.patch.object(os, "killpg") as killpg, self.assertLogs(srv.log, "ERROR"):
            s._pace_loop()
        killpg.assert_not_called()

    def test_a_process_group_that_is_already_gone_is_tolerated(self):
        s = self.bare()
        s.proc = mock.Mock(pid=2 ** 22)
        s.proc.poll.return_value = None
        self.raising_clock(s)
        s.slot.put((1, 7, srv.SOI + b"\x01" * 100 + srv.EOI))
        with mock.patch.object(os, "killpg", side_effect=ProcessLookupError) as killpg, \
                self.assertLogs(srv.log, "ERROR"):
            s._pace_loop()
        killpg.assert_called_once_with(2 ** 22, srv.signal.SIGKILL)
        self.assertTrue(s.slot._closed)

    def test_a_single_failed_send_is_still_only_a_dropped_datagram(self):
        # The contrast case: sendmsg errors keep the pacer and ffmpeg alive (SendErrorTest covers it with
        # a real child; here the process is a mock that must never be signalled).
        s = self.bare()
        s.proc = mock.Mock()
        s.proc.poll.return_value = None

        class Failing:
            def sendmsg(self, *args):
                raise OSError("down")

        s.sock = Failing()
        s.slot.put((1, 7, srv.SOI + b"\x01" * 100 + srv.EOI))
        threading.Timer(0.1, s.slot.close).start()
        with mock.patch.object(os, "killpg") as killpg, self.assertLogs(srv.log, "WARNING") as logs:
            s._pace_loop()
        killpg.assert_not_called()
        self.assertEqual(sum("video send failed" in m for m in logs.output), 1)


class PacerFailureSupervisedTest(AsyncStrictTestCase):
    """The session supervisor treats a dead pacer like any other ffmpeg exit."""

    async def run_session(self, bad_streamers):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        script = Path(tmp.name) / "fake-ffmpeg"
        script.write_text(STAND_IN)
        script.chmod(script.stat().st_mode | stat.S_IXUSR)
        for p in (mock.patch.object(srv, "FFMPEG", str(script)),
                  mock.patch.dict(os.environ, {"FAKE_MODE": "run"}),
                  mock.patch.object(srv, "RESTART_DELAYS", (0.0, 0.0, 0.0))):
            p.start()
            self.addCleanup(p.stop)
        rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(rx.close)
        rx.bind(("127.0.0.1", 0))
        port = rx.getsockname()[1]
        made = []

        def factory(config, mode, ip, video_port, audio_port, shared):
            s = srv.Streamer(config, mode, ip, video_port, audio_port, shared)
            if bad_streamers(len(made)):
                def clock():
                    raise RuntimeError("pacer bug on purpose")

                s.clock = clock
            made.append(s)
            return s

        server = srv.Server(dict(srv.DEFAULT_CONFIG, source="demo", pace=True))
        server.streamer_factory = factory

        async def hook(name):
            pass

        server.run_hook = hook
        before = fd_listing()
        tcp = await asyncio.start_server(server.handle, "127.0.0.1", 0)
        client = Client(*await asyncio.open_connection("127.0.0.1", tcp.sockets[0].getsockname()[1]))
        return server, tcp, client, made, port, before

    async def test_one_pacer_failure_restarts_the_stream_with_a_new_working_pacer(self):
        server, tcp, client, made, port, before = await self.run_session(lambda n: n == 0)
        try:
            await client.send({"type": "hello", "video_port": port, "audio_port": port})
            ok = await client.recv(10)
            notice = await client.recv(10)
            for _ in range(1000):
                if len(made) >= 2 and made[1].frames_sent >= 2:
                    break
                await asyncio.sleep(0.01)
            self.assertEqual(ok["type"], "ok")
            self.assertEqual((notice["type"], notice.get("fatal")), ("error", None))
            self.assertTrue(notice["message"].startswith("capture restarted"))
            self.assertEqual(len(made), 2)
            self.assertLess(made[0].proc.returncode, 0)  # the first ffmpeg was ended, not left running
            self.assertGreaterEqual(made[1].frames_sent, 2)  # the new streamer's own pacer sends video
            self.assertIsNot(made[0].slot, made[1].slot)
        finally:
            await client.close()
            await server.shutdown()
            tcp.close()
            await tcp.wait_closed()
        self.assertIsNone(server.session)
        for s in made:
            self.assertFalse(any(t.is_alive() for t in s.threads))
        self.assertEqual(await fd_settled(before), "")
        with self.assertRaises(ChildProcessError):
            os.waitpid(-1, os.WNOHANG)

    async def test_a_pacer_that_always_fails_ends_in_the_fatal_give_up(self):
        server, tcp, client, made, port, before = await self.run_session(lambda n: True)
        try:
            await client.send({"type": "hello", "video_port": port, "audio_port": port})
            replies = [await client.recv(10) for _ in range(5)]
        finally:
            await client.close()
            await server.shutdown()
            tcp.close()
            await tcp.wait_closed()
        self.assertEqual([r["type"] for r in replies], ["ok", "error", "error", "error", "error"])
        self.assertEqual([r.get("fatal") for r in replies[1:]], [None, None, None, True])
        self.assertEqual(len(made), 4)  # the start and three restarts, as for any other ffmpeg exit
        self.assertIsNone(server.session)
        for s in made:
            self.assertFalse(any(t.is_alive() for t in s.threads))
        self.assertEqual(await fd_settled(before), "")
        with self.assertRaises(ChildProcessError):
            os.waitpid(-1, os.WNOHANG)


class RestartMidFrameTest(AsyncStrictTestCase):
    async def test_a_reader_cut_mid_frame_and_three_restarts_leave_nothing(self):
        script = write_stand_in(self)
        use_stand_in(self, script, "die-mid-frame")
        p = mock.patch.object(srv, "RESTART_DELAYS", (0.0, 0.0, 0.0))
        p.start()
        self.addCleanup(p.stop)
        rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(rx.close)
        rx.bind(("127.0.0.1", 0))
        port = rx.getsockname()[1]
        made = []
        counters = []

        def factory(config, mode, ip, video_port, audio_port, shared):
            streamer = srv.Streamer(config, mode, ip, video_port, audio_port, shared)
            made.append(streamer)
            if shared not in counters:
                counters.append(shared)
            return streamer

        server = srv.Server(dict(srv.DEFAULT_CONFIG, source="demo", pace=True))
        server.streamer_factory = factory

        async def hook(name):
            pass

        server.run_hook = hook
        before = fd_listing()
        threads_before = set(threading.enumerate())
        tcp = await asyncio.start_server(server.handle, "127.0.0.1", 0)
        client = Client(*await asyncio.open_connection("127.0.0.1", tcp.sockets[0].getsockname()[1]))
        try:
            await client.send({"type": "hello", "video_port": port, "audio_port": port})
            replies = [await client.recv(10) for _ in range(5)]
        finally:
            await client.close()
            await server.shutdown()
            tcp.close()
            await tcp.wait_closed()
        self.assertEqual([r["type"] for r in replies], ["ok", "error", "error", "error", "error"])
        self.assertEqual(len(made), 4)  # the start and three restarts
        self.assertEqual(len({id(s.slot) for s in made}), 4)  # each with its own slot, and its own pacer
        self.assertEqual(len(counters), 1)
        final_id = counters[0].frame_id
        self.assertTrue(0 < final_id <= 12)  # three whole frames per run; the cut-off fourth never counts
        self.assertLessEqual(sum(s.frames_sent + s.slot.dropped for s in made), final_id)
        for s in made:
            self.assertFalse(any(t.is_alive() for t in s.threads))
            self.assertEqual(s.sock.fileno(), -1)
        self.assertEqual(await fd_settled(before), "")
        left = {t for t in threading.enumerate() if t not in threads_before and not t.name.startswith("asyncio_")}
        self.assertEqual(left, set())
        with self.assertRaises(ChildProcessError):
            os.waitpid(-1, os.WNOHANG)


if __name__ == "__main__":
    unittest.main()

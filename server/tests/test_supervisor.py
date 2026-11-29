"""The per-session ffmpeg supervisor against a fake streamer: restart, give up, takeover race."""
import asyncio
import unittest
from unittest import mock

from control_harness import ControlTest, srv

STDERR = "Error opening input files: No such file or directory"


class SupervisorTest(ControlTest):
    async def hello_ok(self):
        c = await self.connect()
        self.assertEqual((await self.hello(c))["type"], "ok")
        return c

    async def test_three_restarts_keep_counters_then_fourth_exit_gives_up(self):
        c = await self.hello_ok()
        counters = self.factory.made[0].counters
        first_args = self.factory.made[0].args
        for n in (1, 2, 3):
            self.factory.made[-1].crash()
            reply = await c.recv()
            self.assertEqual(reply, {"type": "error", "message": f"capture restarted: {STDERR}"})
            await self.eventually(lambda: len(self.factory.made) == n + 1, "restart")
            self.assertIs(self.factory.made[-1].counters, counters)
            self.assertEqual(self.factory.made[-1].args, first_args)
            self.assertEqual(self.hooks, ["pre_start"])
        self.factory.made[-1].crash()
        reply = await c.recv()
        self.assertEqual(reply, {"type": "error", "message": f"ffmpeg exited: {STDERR}", "fatal": True})
        await self.eventually(lambda: self.server.session is None and self.hooks[-1] == "post_stop", "give up")
        self.assertEqual(self.hooks, ["pre_start", "post_stop"])
        await c.send({"type": "ping"})
        self.assertEqual((await c.recv())["type"], "pong")  # no "stopped" came before the pong
        self.assertEqual(len(self.factory.live()), 0)
        self.assertEqual(len(self.factory.made), 4)

    async def test_restart_that_fails_to_start_gives_up(self):
        c = await self.hello_ok()
        self.factory.fail_next = 1  # the next start is the restart
        self.factory.made[0].crash()
        self.assertEqual((await c.recv())["message"], f"capture restarted: {STDERR}")
        reply = await c.recv()
        self.assertEqual(reply, {"type": "error", "message": f"ffmpeg exited: {STDERR}", "fatal": True})
        await self.eventually(lambda: self.server.session is None, "session cleared")
        self.assertEqual(self.hooks, ["pre_start", "post_stop"])
        self.assertEqual(len(self.factory.live()), 0)

    async def test_restart_racing_a_takeover_does_nothing(self):
        entered, release = asyncio.Event(), asyncio.Event()

        async def gated_sleep(delay):
            entered.set()
            await release.wait()

        self.server.sleep = gated_sleep
        a, b = await self.connect(), await self.connect()
        self.assertEqual((await self.hello(a))["type"], "ok")
        self.factory.made[0].crash()
        self.assertEqual((await a.recv())["message"], f"capture restarted: {STDERR}")
        await asyncio.wait_for(entered.wait(), 2)  # the supervisor is in its backoff, the lock is free
        self.assertEqual((await self.hello(b))["type"], "ok")
        release.set()
        await asyncio.sleep(0.05)
        self.assertEqual(len(self.factory.made), 2)  # only b's streamer; a's session never restarted
        self.assertEqual(len(self.factory.live()), 1)
        self.assertIs(self.factory.live()[0], self.factory.made[1])

    async def test_empty_reason_has_no_colon(self):
        self.factory.stderr = ""
        c = await self.hello_ok()
        for _ in range(3):
            self.factory.made[-1].crash()
            self.assertEqual((await c.recv())["message"], "capture restarted")
            await self.eventually(lambda s=len(self.factory.made): len(self.factory.made) > s - 1 and
                                  self.factory.made[-1].alive(), "restart")
        self.factory.made[-1].crash()
        self.assertEqual(await c.recv(), {"type": "error", "message": "ffmpeg exited", "fatal": True})

    async def test_check_frames_warns_about_a_silent_card_only(self):
        c = await self.hello_ok()
        streamer = self.factory.made[0]
        streamer.started_at -= srv.NO_FRAMES_TIMEOUT + 1
        await c.send({"type": "ping"})
        self.assertEqual((await c.recv())["type"], "pong")
        warning = await c.recv()
        self.assertTrue(warning["message"].startswith("no frames from the capture card"))
        self.assertNotIn("fatal", warning)
        # A dead ffmpeg is the supervisor's business, not check_frames'.
        streamer.crash()
        self.assertEqual((await c.recv())["message"], f"capture restarted: {STDERR}")

class SupervisorFailureTest(ControlTest):
    """An unexpected exception must end the session the way a give-up does, never strand it."""

    async def hello_ok(self):
        c = await self.connect()
        self.assertEqual((await self.hello(c))["type"], "ok")
        return c

    async def assert_gave_up(self, c, message):
        self.assertEqual((await c.recv())["message"], f"capture restarted: {STDERR}")
        self.assertEqual(await c.recv(), {"type": "error", "message": message, "fatal": True})
        await self.eventually(lambda: self.server.session is None, "session cleared")
        self.assertEqual(self.hooks, ["pre_start", "post_stop"])
        self.assertEqual(len(self.factory.live()), 0)
        await c.send({"type": "ping"})
        self.assertEqual((await c.recv())["type"], "pong")  # the connection itself is fine

    async def test_factory_failure_on_restart_gives_up(self):
        c = await self.hello_ok()

        def failing(*args):
            raise OSError(24, "Too many open files")

        self.server.streamer_factory = failing
        self.factory.made[0].crash()
        await self.assert_gave_up(c, f"ffmpeg exited: {STDERR}")

    async def test_unexpected_exception_in_the_supervisor_gives_up_and_is_logged(self):
        async def broken_sleep(delay):
            raise RuntimeError("boom")

        self.server.sleep = broken_sleep
        c = await self.hello_ok()
        with self.assertLogs(srv.log, "ERROR") as logs:
            self.factory.made[0].crash()
            await self.assert_gave_up(c, "internal error; see the server log")
        self.assertTrue(any("boom" in line for line in logs.output), logs.output)

    async def test_streamer_factory_failure_on_first_start_is_fatal_and_paired(self):
        def failing(*args):
            raise OSError(24, "Too many open files")

        self.server.streamer_factory = failing
        c = await self.connect()
        reply = await self.hello(c)
        self.assertEqual(reply["type"], "error")
        self.assertIs(reply["fatal"], True)
        self.assertTrue(reply["message"].startswith("couldn't start ffmpeg: "), reply)
        self.assertEqual(self.hooks, ["pre_start", "post_stop"])
        self.assertIsNone(self.server.session)
        await c.send({"type": "ping"})
        self.assertEqual((await c.recv())["type"], "pong")

    async def test_cancelling_the_supervisor_is_not_a_failure(self):
        c = await self.hello_ok()
        task = self.server.session.supervisor
        task.cancel()
        await asyncio.wait_for(asyncio.wait([task]), 2)
        self.assertTrue(task.cancelled())
        self.assertIsNotNone(self.server.session)  # cancelling is not the give-up path
        self.assertEqual(self.hooks, ["pre_start"])
        await c.close()

    async def test_each_streamer_is_stopped_exactly_once_on_give_up(self):
        c = await self.hello_ok()
        for _ in range(3):
            self.factory.made[-1].crash()
            await c.recv()
            await self.eventually(lambda n=len(self.factory.made): len(self.factory.made) > n or
                                  self.factory.made[-1].alive(), "restart")
        self.factory.made[-1].crash()
        self.assertTrue((await c.recv())["fatal"])
        await self.eventually(lambda: self.server.session is None, "give up")
        self.assertEqual([s.stop_calls for s in self.factory.made], [1, 1, 1, 1])

    async def test_restart_history_keeps_only_the_window(self):
        c = await self.hello_ok()
        session = self.server.session
        with mock.patch.object(srv, "RESTART_WINDOW", 0.05):
            for n in range(3):
                self.factory.made[-1].crash()
                await c.recv()
                await self.eventually(lambda n=n: len(self.factory.made) == n + 2, "restart")
                await asyncio.sleep(0.08)
        self.assertEqual(len(session.restarts), 1)  # older entries were dropped as new ones were added


if __name__ == "__main__":
    unittest.main()

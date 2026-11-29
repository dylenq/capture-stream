"""The per-session ffmpeg supervisor against a fake streamer: restart, give up, takeover race."""
import asyncio
import unittest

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


if __name__ == "__main__":
    unittest.main()

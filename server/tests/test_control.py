"""Control protocol over loopback with a fake streamer (TEST-02): hello, takeover, failed start,
hostile input, ping timeout, bye and shutdown."""
import asyncio
import threading
import unittest

from control_harness import ControlTest, srv


class HelloTest(ControlTest):
    async def test_successful_hello_reply(self):
        c = await self.connect()
        reply = await self.hello(c)
        self.assertEqual(reply["type"], "ok")
        self.assertEqual(reply["mode"], "720p60")
        self.assertEqual(reply["modes"], list(srv.DEFAULT_CONFIG["modes"]))
        self.assertEqual((reply["width"], reply["height"], reply["fps"]), (1280, 720, 60))
        self.assertEqual(self.hooks, ["pre_start"])

    async def test_simultaneous_hellos_leave_one_streamer(self):
        gate = threading.Event()
        self.factory.gates.append(gate)
        a, b = await self.connect(), await self.connect()
        await a.send({"type": "hello"})
        await self.eventually(lambda: self.factory.made and self.factory.made[0].begun.is_set(), "first start")
        await b.send({"type": "hello"})
        await asyncio.sleep(0.05)
        self.assertEqual(len(self.factory.made), 1)  # the second hello waits on the lock
        gate.set()
        self.assertEqual((await a.recv())["type"], "ok")
        self.assertEqual((await a.recv())["type"], "stopped")
        self.assertEqual((await b.recv())["type"], "ok")
        self.assertEqual(len(self.factory.live()), 1)

    async def test_failed_start_is_fatal_and_connection_stays_usable(self):
        self.factory.fail_next = 1
        c = await self.connect()
        reply = await self.hello(c)
        self.assertEqual(reply["type"], "error")
        self.assertIs(reply["fatal"], True)
        self.assertTrue(reply["message"].startswith("couldn't start ffmpeg: "))
        self.assertEqual(self.hooks, ["pre_start", "post_stop"])
        self.assertIsNone(self.server.session)
        await c.send({"type": "ping"})
        self.assertEqual((await c.recv())["type"], "pong")
        self.assertEqual((await self.hello(c))["type"], "ok")

    async def test_unknown_mode(self):
        c = await self.connect()
        reply = await self.hello(c, mode="4k")
        self.assertEqual(reply["message"], "unknown mode 4k")
        self.assertEqual(reply["modes"], list(srv.DEFAULT_CONFIG["modes"]))
        self.assertEqual(self.factory.made, [])

    async def test_bad_port_forms(self):
        c = await self.connect()
        for value in (None, "47101", 47101.0, True, 0, 70000, -1):
            with self.subTest(value=value):
                reply = await self.hello(c, video_port=value)
                self.assertEqual(reply["message"], "video_port must be a whole number from 1 to 65535")
        self.assertEqual(self.factory.made, [])

    async def test_hello_while_closing_is_refused(self):
        self.server.closing = True
        c = await self.connect()
        reply = await self.hello(c)
        self.assertEqual(reply["message"], "server is shutting down")
        self.assertIs(reply["fatal"], True)
        self.assertEqual(self.factory.made, [])

    async def test_cancelled_handler_still_ends_with_no_streamer(self):
        handlers = []

        async def tracked(reader, writer):
            handlers.append(asyncio.current_task())
            await self.server.handle(reader, writer)

        tcp = await asyncio.start_server(tracked, "127.0.0.1", 0)
        self.addCleanup(tcp.wait_closed)
        self.addCleanup(tcp.close)
        gate = threading.Event()
        self.factory.gates.append(gate)
        reader, writer = await asyncio.open_connection("127.0.0.1", tcp.sockets[0].getsockname()[1])
        try:
            writer.write(b'{"type": "hello"}\n')
            await writer.drain()
            await self.eventually(lambda: self.factory.made and self.factory.made[0].begun.is_set(), "start")
            handlers[0].cancel()
            gate.set()
            await self.eventually(lambda: self.server.session is None and self.factory.made[0].stop_calls == 1,
                                  "the shielded start to be stopped")
            self.assertEqual(self.factory.made[0].start_calls, 1)
            self.assertEqual(len(self.factory.live()), 0)
        finally:
            writer.close()
            await writer.wait_closed()
            gate.set()


if __name__ == "__main__":
    unittest.main()

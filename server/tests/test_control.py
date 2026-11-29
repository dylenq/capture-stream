"""Control protocol over loopback with a fake streamer (TEST-02): hello, takeover, failed start,
hostile input, ping timeout, bye and shutdown."""
import asyncio
import threading
import unittest

from unittest import mock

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


class HostileInputTest(ControlTest):
    NOT_AN_OBJECT = {"type": "error", "message": 'expected a JSON object with a "type"'}

    async def assert_ponged(self, client):
        await client.send({"type": "ping", "t": 1})
        self.assertEqual((await client.recv())["type"], "pong")

    async def test_lines_that_are_not_typed_objects_get_an_error_and_the_connection_lives(self):
        c = await self.connect()
        for line in (b"[1]\n", b"[1,2]\n", b'"hello"\n', b"null\n", b"123\n", b"{}\n",
                     b"\xff\xfe\x80 not utf-8\n", b'{"x": 1}\n', b'{"type": 5}\n',
                     b'{"type": ["hello"]}\n', b"not json\n"):
            with self.subTest(line=line):
                await c.raw(line)
                self.assertEqual(await c.recv(), self.NOT_AN_OBJECT)
                await self.assert_ponged(c)

    async def test_unknown_type_is_ignored_silently(self):
        c = await self.connect()
        await c.raw(b'{"type": "from-the-future", "x": 1}\n')
        await self.assert_ponged(c)  # the next reply is the pong, so nothing was sent for it

    async def test_deeply_nested_json_gets_an_error(self):
        c = await self.connect()
        await c.raw(b"[" * 5000 + b"\n")
        self.assertEqual(await c.recv(), self.NOT_AN_OBJECT)
        await self.assert_ponged(c)

    async def test_oversize_line_drops_only_that_client(self):
        bad, good = await self.connect(), await self.connect()
        self.assertEqual((await self.hello(bad))["type"], "ok")
        await bad.raw(b"x" * 70000 + b"\n")
        self.assertIsNone(await bad.recv())  # EOF
        await self.eventually(lambda: self.server.session is None and self.hooks[-1:] == ["post_stop"],
                              "the dropped client's session to stop")
        await self.assert_ponged(good)


class LifetimeTest(ControlTest):
    async def test_ping_timeout_stops_the_session(self):
        c = await self.connect()
        await c.send({"type": "ping"})
        self.assertEqual((await c.recv())["type"], "pong")  # its handler now waits with the 5 s limit
        with mock.patch.object(srv, "PING_TIMEOUT", 0.1):
            c2 = await self.connect()
            self.assertEqual((await self.hello(c2))["type"], "ok")
            await self.eventually(lambda: self.server.session is None, "silent client dropped")
        self.assertEqual(self.hooks, ["pre_start", "post_stop"])
        self.assertEqual(len(self.factory.live()), 0)
        await c.send({"type": "ping"})
        self.assertEqual((await c.recv())["type"], "pong")

    async def test_takeover_tells_the_first_client(self):
        a, b = await self.connect(), await self.connect()
        self.assertEqual((await self.hello(a))["type"], "ok")
        self.assertEqual((await self.hello(b))["type"], "ok")
        self.assertEqual(await a.recv(), {"type": "stopped", "reason": "another client connected"})
        self.assertEqual(len(self.factory.live()), 1)
        self.assertEqual(self.hooks, ["pre_start", "post_stop", "pre_start"])

    async def test_bye_stops_the_session(self):
        c = await self.connect()
        self.assertEqual((await self.hello(c))["type"], "ok")
        await c.send({"type": "bye"})
        await self.eventually(lambda: self.server.session is None, "session stopped")
        self.assertEqual(self.hooks, ["pre_start", "post_stop"])
        self.assertEqual(len(self.factory.live()), 0)

    async def test_shutdown_stops_session_closes_clients_and_refuses_hellos(self):
        a = await self.connect()
        self.assertEqual((await self.hello(a))["type"], "ok")
        late = await self.connect()
        await self.server.shutdown()
        self.assertEqual(self.hooks, ["pre_start", "post_stop"])
        self.assertIsNone(self.server.session)
        self.assertIsNone(await a.recv())  # EOF
        self.assertIsNone(await late.recv())
        fresh = await self.connect()
        reply = await self.hello(fresh)
        self.assertEqual((reply["message"], reply["fatal"]), ("server is shutting down", True))
        self.assertEqual(len(self.factory.live()), 0)

    async def test_shutdown_without_a_session_still_closes_writers(self):
        c = await self.connect()
        await self.server.shutdown()
        self.assertEqual(self.hooks, [])
        self.assertIsNone(await c.recv())


if __name__ == "__main__":
    unittest.main()

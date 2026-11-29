"""Control sends: bounded in time (CR-01) and serialised per writer (WR-03), against a fake writer
whose drain() can be held, so nothing depends on kernel buffer sizes."""
import asyncio
import json
import unittest
from unittest import mock

from control_harness import ControlTest, srv


class FakeTransport:
    def __init__(self):
        self.aborted = False

    def abort(self):
        self.aborted = True


class FakeWriter:
    """Stands in for a StreamWriter. While `gate` is unset, drain() waits like a client that stopped
    reading; with gate None it returns at once. It counts drains running at the same time."""

    def __init__(self, gate=None, peer=("127.0.0.1", 50000)):
        self.gate = gate
        self.peer = peer
        self.data = []
        self.active = 0
        self.max_active = 0
        self.closed = False
        self.transport = FakeTransport()

    def write(self, data):
        self.data.append(data)

    async def drain(self):
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            if self.gate is not None:
                await self.gate.wait()
        finally:
            self.active -= 1

    def close(self):
        self.closed = True

    def get_extra_info(self, name):
        return self.peer if name == "peername" else None

    def messages(self):
        return [json.loads(d) for d in self.data]


def feed(*lines):
    reader = asyncio.StreamReader()
    for line in lines:
        reader.feed_data(line)
    return reader


class BoundedSendTest(ControlTest):
    async def test_send_to_a_stalled_client_times_out_and_drops_its_transport(self):
        writer = FakeWriter(gate=asyncio.Event())
        with mock.patch.object(srv, "SEND_TIMEOUT", 0.05):
            with self.assertRaises(TimeoutError):
                await asyncio.wait_for(srv.send(writer, {"type": "pong"}), 2)
        self.assertTrue(writer.transport.aborted)

    async def test_handler_of_a_stalled_client_ends_and_stops_its_session(self):
        writer = FakeWriter(gate=asyncio.Event())
        reader = feed(b'{"type": "hello"}\n')  # no EOF: only the stalled send can end the handler
        with mock.patch.object(srv, "SEND_TIMEOUT", 0.05):
            await asyncio.wait_for(self.server.handle(reader, writer), 2)
        self.assertIsNone(self.server.session)
        self.assertEqual(len(self.factory.made), 1)
        self.assertEqual(len(self.factory.live()), 0)
        self.assertEqual(self.hooks, ["pre_start", "post_stop"])
        self.assertTrue(writer.closed)

    async def test_stalled_pong_ends_the_handler(self):
        writer = FakeWriter(gate=asyncio.Event())
        reader = feed(b'{"type": "ping", "t": 1}\n')
        with mock.patch.object(srv, "SEND_TIMEOUT", 0.05):
            await asyncio.wait_for(self.server.handle(reader, writer), 2)
        self.assertTrue(writer.transport.aborted)


class SerialisedSendTest(ControlTest):
    async def test_concurrent_sends_to_one_writer_never_overlap_in_drain(self):
        gate = asyncio.Event()
        writer = FakeWriter(gate=gate)
        first = asyncio.ensure_future(srv.send(writer, {"n": 1}))
        await self.eventually(lambda: writer.active == 1, "first drain")
        second = asyncio.ensure_future(srv.send(writer, {"n": 2}))
        await asyncio.sleep(0.05)
        self.assertEqual(writer.active, 1)  # the second send waits its turn
        gate.set()
        await asyncio.wait_for(asyncio.gather(first, second), 2)
        self.assertEqual(writer.max_active, 1)
        self.assertEqual(writer.messages(), [{"n": 1}, {"n": 2}])

    async def test_the_queued_ok_drain_is_serialised_with_other_sends(self):
        gate = asyncio.Event()
        writer = FakeWriter(gate=gate)
        reader = feed(b'{"type": "hello"}\n')
        handler = asyncio.ensure_future(self.server.handle(reader, writer))
        await self.eventually(lambda: writer.active == 1, "the handler's drain of the ok")
        quiet = asyncio.ensure_future(srv.send_quietly(writer, {"type": "error", "message": "x"}))
        await asyncio.sleep(0.05)
        self.assertEqual(writer.active, 1)
        gate.set()
        await asyncio.wait_for(quiet, 2)
        self.assertEqual(writer.max_active, 1)
        self.assertEqual([m["type"] for m in writer.messages()], ["ok", "error"])
        reader.feed_eof()
        await asyncio.wait_for(handler, 2)
        self.assertIsNone(self.server.session)


if __name__ == "__main__":
    unittest.main()

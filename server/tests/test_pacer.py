"""The video pacer: reader to one-frame slot to pacer to gathering sendmsg.

The pacer is only ever tested through an injected clock, sleep and yield, so no test waits for
real time or asserts on how long anything took.
"""
import os
import threading

from loader import StrictTestCase, load_module

srv = load_module("capture_streamd_pacer", "server/capture-streamd.py")

MODE = srv.DEFAULT_CONFIG["modes"]["720p60"]
INTERVAL = 1 / 60


class FakeTime:
    """A clock that only moves when the pacer sleeps or yields. It starts at 1000.0 on purpose: near
    that value a tiny sleep cannot move a float clock, which is how a naive wait loop hangs."""

    def __init__(self, overshoot=0.0, yield_step=10e-6):
        self.now = 1000.0
        self.overshoot = overshoot
        self.yield_step = yield_step
        self.sleeps = []
        self.yields = 0
        self.calls = 0
        self.on_sleep = None  # called after the sleep is recorded, before the clock moves

    def clock(self):
        self.calls += 1
        return self.now

    def sleep(self, seconds):
        self.calls += 1
        self.sleeps.append(seconds)
        if self.on_sleep:
            self.on_sleep(len(self.sleeps))
        self.now += seconds + self.overshoot

    def yield_(self):
        self.calls += 1
        self.yields += 1
        if self.yields > 100000:
            raise AssertionError("the wait did not end: 100000 yields")
        self.now += self.yield_step

    def install(self, streamer):
        streamer.clock = self.clock
        streamer.pace_sleep = self.sleep
        streamer.pace_yield = self.yield_
        return self


class RecordingSocket:
    """Only sendmsg, like the pacer's use of it; closes the slot after `limit` datagrams so the pacer
    loop ends on the test thread."""

    def __init__(self, fake, slot=None, limit=None):
        self.fake = fake
        self.slot = slot
        self.limit = limit
        self.sent = []  # (time on the fake clock, joined bytes, address)
        self.errors = {}  # 1-based datagram number to the exception to raise

    def sendmsg(self, buffers, ancdata, flags, addr):
        n = len(self.sent) + 1
        if n in self.errors:
            self.sent.append(None)
            raise self.errors[n]
        self.sent.append((self.fake.now, b"".join(bytes(b) for b in buffers), addr))
        if self.limit is not None and n >= self.limit:
            self.slot.close()
        return sum(len(b) for b in buffers)


def jpeg(size):
    return srv.SOI + b"\x01" * (size - 5) + srv.EOI


def old_datagrams(frame_id, frame, captured):
    """What the pre-pacing code put on the wire: header + payload, one concatenation per datagram."""
    count = (len(frame) + srv.VIDEO_PAYLOAD - 1) // srv.VIDEO_PAYLOAD
    return [srv.VIDEO_HEADER.pack(b"CV", 1, 0, frame_id, i, count, captured)
            + frame[i * srv.VIDEO_PAYLOAD:(i + 1) * srv.VIDEO_PAYLOAD] for i in range(count)]


class PacerCase(StrictTestCase):
    def streamer(self, **config):
        s = srv.Streamer(dict(srv.DEFAULT_CONFIG, **config), MODE, "127.0.0.1", 47101, 47102)
        self.addCleanup(s.sock.close)
        return s


class TracerTest(PacerCase):
    def test_one_frame_from_the_reader_through_slot_and_pacer_to_sendmsg(self):
        s = self.streamer()
        fake = FakeTime().install(s)
        rec = s.sock = RecordingSocket(fake, s.slot)
        frame = jpeg(60000)
        count = (len(frame) + 1379) // 1380
        rec.limit = count
        stamp = 0x1112131415161718
        orig = srv.now_us
        srv.now_us = lambda: stamp
        self.addCleanup(setattr, srv, "now_us", orig)

        r, w = os.pipe()
        stream = os.fdopen(r, "rb", buffering=0)
        t = threading.Thread(target=s._video_loop, args=(stream,), daemon=True)
        t.start()
        with os.fdopen(w, "wb", buffering=0) as out:
            out.write(frame)
        t.join(5)
        self.assertFalse(t.is_alive())
        self.assertEqual(fake.calls, 0)  # the reader never touched the clock, the wait or the yield
        self.assertEqual(rec.sent, [])  # and sent nothing itself
        self.assertTrue(s.slot.pending)

        s._pace_loop()  # the slot was closed by the recorder after the last datagram

        self.assertEqual([d[1] for d in rec.sent], old_datagrams(1, frame, stamp))
        self.assertTrue(all(d[2] == ("127.0.0.1", 47101) for d in rec.sent))
        self.assertEqual(len(rec.sent), count)
        plan = srv.pace_plan(count, INTERVAL, 0.25, 4)
        self.assertGreater(len(plan), 1)
        for first, _last, offset in plan:
            at = rec.sent[first][0] - 1000.0
            self.assertGreaterEqual(at, offset)
            self.assertLess(at, offset + 11e-6)
        self.assertEqual(s.frames_sent, 1)


class StopLogTest(PacerCase):
    def test_default_config_logs_the_pacer_drop_count(self):
        s = self.streamer()
        with self.assertLogs(srv.log, "INFO") as logs:
            s.stop()
        self.assertIn("stopped after 0 frames, 0 dropped by the pacer", logs.output[-1])

    def test_pace_off_has_no_pacer_clause(self):
        s = self.streamer(pace=False)
        with self.assertLogs(srv.log, "INFO") as logs:
            s.stop()
        self.assertTrue(logs.output[-1].endswith("stopped after 0 frames"))

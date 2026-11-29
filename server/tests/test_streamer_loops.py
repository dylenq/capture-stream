"""Streamer reader loops: shared counters, bounded splitter buffer, send errors that never kill a thread."""
import os
import threading
import time
from unittest import mock

from loader import StrictTestCase, load_module

srv = load_module("capture_streamd_loops", "server/capture-streamd.py")

MODE = srv.DEFAULT_CONFIG["modes"]["720p60"]


def make(counters=None):
    s = srv.Streamer(dict(srv.DEFAULT_CONFIG, pace=False), MODE, "127.0.0.1", 47101, 47102, counters)
    return s


class Recorder:
    def __init__(self, *errors):
        self.errors = list(errors)
        self.sent = []

    def sendto(self, data, addr):
        if self.errors:
            raise self.errors.pop(0)
        self.sent.append(data)

    def sendmsg(self, buffers, ancdata, flags, addr):
        if self.errors:
            raise self.errors.pop(0)
        self.sent.append(b"".join(bytes(b) for b in buffers))


class LoopCase(StrictTestCase):
    def streamer(self, counters=None):
        s = make(counters)
        self.addCleanup(s.sock.close)
        return s

    def run_loop(self, streamer, loop, writes, between=None):
        r, w = os.pipe()
        stream = os.fdopen(r, "rb", buffering=0)
        t = threading.Thread(target=loop, args=(stream,), daemon=True)
        t.start()
        with os.fdopen(w, "wb", buffering=0) as out:
            for data in writes:
                out.write(data)
                if between:
                    between()
        t.join(5)
        self.assertFalse(t.is_alive())

    def poll(self, condition):
        for _ in range(400):
            if condition():
                return
            time.sleep(0.005)
        self.fail("condition not reached")


class CountersTest(LoopCase):
    def test_defaults_and_sharing(self):
        c = srv.Counters()
        self.assertEqual((c.frame_id, c.audio_seq), (0, 0))
        self.assertIs(self.streamer(c).counters, c)
        self.assertIsInstance(self.streamer().counters, srv.Counters)

    def test_numbering_continues_across_streamers(self):
        c = srv.Counters()
        frame = b"\xff\xd8\xff\x01\xff\xd9"
        for _ in range(2):
            s = self.streamer(c)
            s.sock = Recorder()
            self.run_loop(s, s._video_loop, [frame * 2])
        self.assertEqual(c.frame_id, 4)


class BufferCapTest(LoopCase):
    def test_no_boundary_stream_is_capped_with_one_warning(self):
        s = self.streamer()
        s.sock = Recorder()
        junk = srv.SOI + b"\x01" * 4096
        with mock.patch.object(srv, "MAX_FRAME_BUFFER", 1024), self.assertLogs(srv.log, "WARNING") as logs:
            self.run_loop(s, s._video_loop, [junk, junk, junk],
                          between=lambda: self.poll(lambda: "overflow" in s._warned))
        self.assertLessEqual(s.buffer_peak, 1024 + 262144)
        self.assertEqual(sum("no JPEG frame boundary" in m for m in logs.output), 1)

    def test_normal_frame_split_across_reads_completes(self):
        s = self.streamer()
        rec = s.sock = Recorder()
        frame = srv.SOI + b"\x01" * 600 + srv.EOI
        with mock.patch.object(srv, "MAX_FRAME_BUFFER", 1024):
            self.run_loop(s, s._video_loop, [frame[:300], frame[300:]],
                          between=lambda: time.sleep(0.05))
        self.assertEqual(s.frames_sent, 1)
        self.assertEqual(len(rec.sent), 1)
        self.assertNotIn("overflow", s._warned)


class SendErrorTest(LoopCase):
    def test_send_errors_drop_datagram_and_warn_once(self):
        s = self.streamer()
        s.sock = Recorder(OSError("x"), TypeError("y"), ValueError("z"))
        frame = srv.SOI + b"\x01" * 10 + srv.EOI
        with self.assertLogs(srv.log, "WARNING") as logs:
            for i in range(3):
                s._send_frame(i, frame)
            self.assertEqual(s.frames_sent, 0)
            s._send_frame(9, frame)
        self.assertEqual(s.frames_sent, 1)
        self.assertEqual(sum("send failed" in m for m in logs.output), 1)

    def test_audio_loop_survives_send_errors(self):
        s = self.streamer()
        s.sock = Recorder(OSError("x"), TypeError("y"))
        with self.assertLogs(srv.log, "WARNING") as logs:
            self.run_loop(s, s._audio_loop, [b"\0" * (srv.AUDIO_CHUNK * 4)])
        self.assertEqual(s.counters.audio_seq, 4)
        self.assertEqual(len(s.sock.sent), 2)
        self.assertEqual(sum("send failed" in m for m in logs.output), 1)

"""tools/probe.py frame-loss counting: incomplete (some datagrams arrived) and missing (none did)."""
import json
import re
import socket
import subprocess
import sys
import threading
import time

from loader import ROOT, StrictTestCase, load_module

probe = load_module("probe_loss", "tools/probe.py")


class FrameLossTest(StrictTestCase):
    def test_nothing_complete_counts_nothing(self):
        self.assertEqual(probe.frame_loss([], {5: 1}), (0, 0))

    def test_partial_and_missing_are_counted_apart(self):
        # IDs 1..9 span; 1, 4, 5, 9 complete; 2 and 7 partial; 3, 6, 8 never seen
        self.assertEqual(probe.frame_loss([1, 4, 5, 9], {2: 1, 7: 1}), (2, 3))

    def test_partial_frames_outside_the_span_are_not_counted(self):
        self.assertEqual(probe.frame_loss([10, 12], {9: 1, 13: 1}), (0, 1))

    def test_a_stray_duplicate_of_a_complete_frame_is_not_incomplete(self):
        self.assertEqual(probe.frame_loss([1, 2, 3], {2: 1}), (0, 0))


def free_udp_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class ProbeLineTest(StrictTestCase):
    """Run the real probe against a scripted sender and read the `video:` line it prints."""

    def test_the_video_line_reports_incomplete_and_missing_separately(self):
        control = socket.socket()
        self.addCleanup(control.close)
        control.bind(("127.0.0.1", 0))
        control.listen(1)
        video_port, audio_port = free_udp_port(), free_udp_port()
        got_hello = threading.Event()

        def serve():
            conn, _ = control.accept()
            with conn, conn.makefile("rwb") as f:
                for line in f:
                    msg = json.loads(line)
                    if msg["type"] == "hello":
                        got_hello.set()
                    elif msg["type"] == "ping":
                        reply = {"type": "pong", "t": msg["t"], "server_t": time.time()}
                        f.write(json.dumps(reply).encode() + b"\n")
                        f.flush()
                    elif msg["type"] == "bye":
                        return

        server = threading.Thread(target=serve, daemon=True)
        server.start()
        header = probe.VIDEO_HEADER
        out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(out.close)

        def send(frame_id, indexes, count=3):
            for index in indexes:
                out.sendto(header.pack(b"CV", 1, 0, frame_id, index, count, 1) + b"x" * 100,
                           ("127.0.0.1", video_port))

        child = subprocess.Popen([sys.executable, str(ROOT / "tools" / "probe.py"), "127.0.0.1", "--port",
                                  str(control.getsockname()[1]), "--video-port", str(video_port),
                                  "--audio-port", str(audio_port), "--seconds", "1"],
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(child.stdout.close)
        self.addCleanup(lambda: child.poll() is None and child.kill())
        self.assertTrue(got_hello.wait(10))  # the probe bound its sockets before it said hello
        send(1, (0, 1, 2))   # complete
        send(2, (0, 1))      # incomplete
        # 3 and 4: no datagram at all
        send(5, (0, 1, 2))   # complete
        send(6, (2,))        # incomplete
        send(7, (0, 1, 2))   # complete
        send(8, (1,))        # arrives last, after the final complete frame: outside the span
        text, _ = child.communicate(timeout=20)
        server.join(5)
        line = next(x for x in text.splitlines() if x.startswith("video: "))
        match = re.fullmatch(r"video: (\d+) complete frames, (\d+) incomplete, (\d+) missing, ([\d.]+) fps, "
                             r"([\d.]+) Mbps", line)
        self.assertIsNotNone(match, line)
        self.assertEqual([int(match[i]) for i in (1, 2, 3)], [3, 2, 2], text)

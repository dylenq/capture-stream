"""Golden wire bytes: server, tools/probe.py and the committed fixtures must agree (TEST-04).

The fixtures are read, never regenerated; see client/Tests/CaptureStreamTests/Fixtures/README.md
for the field table. The Swift WireTests check the client parser against the same files.
"""
import re

from loader import ROOT, StrictTestCase, load_module

srv = load_module("capture_streamd", "server/capture-streamd.py")
probe = load_module("probe", "tools/probe.py")

FIXTURES = ROOT / "client/Tests/CaptureStreamTests/Fixtures"

# Field values from Fixtures/README.md.
VIDEO_FIELDS = (b"CV", 1, 0, 0x01020304, 0x0105, 0x0209, 0x1112131415161718)
VIDEO_PAYLOAD = bytes.fromhex("ffd8ffd9")
AUDIO_FIELDS = (b"CA", 1, 0, 0x0A0B0C0D, 0x2122232425262728)
AUDIO_PAYLOAD = bytes.fromhex("a0a1a2a3a4a5a6a7")


class GoldenFixtureTest(StrictTestCase):
    def test_video_matches_fixture_for_server_and_probe(self):
        fixture = (FIXTURES / "video_packet.bin").read_bytes()
        for module in (srv, probe):
            with self.subTest(module=module.__name__):
                self.assertEqual(module.VIDEO_HEADER.pack(*VIDEO_FIELDS) + VIDEO_PAYLOAD, fixture)

    def test_audio_matches_fixture_for_server_and_probe(self):
        fixture = (FIXTURES / "audio_packet.bin").read_bytes()
        for module in (srv, probe):
            with self.subTest(module=module.__name__):
                self.assertEqual(module.AUDIO_HEADER.pack(*AUDIO_FIELDS) + AUDIO_PAYLOAD, fixture)

    def test_layouts_agree(self):
        # struct.Struct has no __eq__, so compare format and size.
        self.assertEqual(srv.VIDEO_HEADER.format, probe.VIDEO_HEADER.format)
        self.assertEqual(srv.AUDIO_HEADER.format, probe.AUDIO_HEADER.format)
        self.assertEqual(srv.VIDEO_HEADER.size, 20)
        self.assertEqual(probe.VIDEO_HEADER.size, 20)
        self.assertEqual(srv.AUDIO_HEADER.size, 16)
        self.assertEqual(probe.AUDIO_HEADER.size, 16)


class PayloadSizeTest(StrictTestCase):
    def test_video_payload_is_1380(self):
        # The client's Wire.videoPayloadSize must say the same; the Swift side asserts its own literal.
        self.assertEqual(srv.VIDEO_PAYLOAD, 1380)


class SendFrameCallSiteTest(StrictTestCase):
    """Ties the real pack() call in Streamer._send_frame (argument order) to the layout."""

    def test_send_frame_header_fields(self):
        streamer = srv.Streamer(srv.DEFAULT_CONFIG, srv.DEFAULT_CONFIG["modes"]["720p60"],
                                "127.0.0.1", 47101, 47102)
        self.addCleanup(streamer.sock.close)
        sent = []

        class Recorder:
            def sendmsg(self, buffers, ancdata, flags, addr):
                sent.append((b"".join(bytes(b) for b in buffers), addr))

        real_sock = streamer.sock
        streamer.sock = Recorder()
        original_now = srv.now_us
        srv.now_us = lambda: 0x1112131415161718
        self.addCleanup(setattr, srv, "now_us", original_now)

        streamer._send_frame(0x01020304, VIDEO_PAYLOAD)
        streamer.sock = real_sock

        self.assertEqual(len(sent), 1)
        data, addr = sent[0]
        self.assertEqual(addr, ("127.0.0.1", 47101))
        magic, version, flags, frame_id, index, count, captured = srv.VIDEO_HEADER.unpack_from(data)
        self.assertEqual(magic, b"CV")
        self.assertEqual(version, 1)
        self.assertEqual(flags, 0)
        self.assertEqual(frame_id, 0x01020304)
        self.assertEqual((index, count), (0, 1))
        self.assertEqual(captured, 0x1112131415161718)
        self.assertEqual(data[srv.VIDEO_HEADER.size:], VIDEO_PAYLOAD)


PAYLOAD_SIZE_PATTERN = re.compile(r"static let videoPayloadSize = (\d+)")


class CrossLanguagePayloadSizeTest(StrictTestCase):
    """The server's slice size and the client's Wire.videoPayloadSize must be the same number."""

    def test_pattern_reads_a_number_and_rejects_other_text(self):
        self.assertEqual(PAYLOAD_SIZE_PATTERN.search("    static let videoPayloadSize = 1380").group(1), "1380")
        self.assertEqual(PAYLOAD_SIZE_PATTERN.search("static let videoPayloadSize = 1000").group(1), "1000")
        self.assertIsNone(PAYLOAD_SIZE_PATTERN.search("static let videoPayloadSize = abc"))
        self.assertIsNone(PAYLOAD_SIZE_PATTERN.search("static let audioPayloadSize = 1380"))

    def test_client_and_server_slice_sizes_are_1380(self):
        text = (ROOT / "client/Sources/CaptureStream/Protocol.swift").read_text()
        match = PAYLOAD_SIZE_PATTERN.search(text)
        self.assertIsNotNone(match, "Protocol.swift no longer declares static let videoPayloadSize")
        size = int(match.group(1))
        self.assertEqual(size, srv.VIDEO_PAYLOAD)
        self.assertEqual(size, srv.MAX_DATAGRAM - srv.VIDEO_HEADER.size)
        self.assertEqual(size, 1380)

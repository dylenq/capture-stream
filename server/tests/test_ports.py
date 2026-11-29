"""Port handling as it behaves today.

TEST-01 asks for port validation tests. There is no validation yet, so this is satisfied as
"ports are accepted unvalidated today"; real validation tests arrive with SRV-03 in Phase 2.
"""
import os
import tempfile

from loader import StrictTestCase, load_module

srv = load_module("capture_streamd", "server/capture-streamd.py")


class PortsTest(StrictTestCase):
    def test_default_control_port(self):
        self.assertEqual(srv.DEFAULT_CONFIG["control_port"], 47100)

    def test_out_of_range_control_port_passes_through(self):
        # Pinned: SRV-03 will reject ports outside 1-65535; update this test then.
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "c.toml")
            with open(path, "w") as f:
                f.write("control_port = 99999\n")
            self.assertEqual(srv.load_config(path)["control_port"], 99999)

    def test_streamer_accepts_invalid_client_ports(self):
        # Pinned: SRV-03 will validate hello ports; update this test then.
        streamer = srv.Streamer(srv.DEFAULT_CONFIG, srv.DEFAULT_CONFIG["modes"]["720p60"],
                                "127.0.0.1", 99999, -5)
        self.addCleanup(streamer.sock.close)
        self.assertEqual(streamer.video_addr, ("127.0.0.1", 99999))
        self.assertEqual(streamer.audio_addr, ("127.0.0.1", -5))

    def test_wire_constants(self):
        self.assertEqual(srv.PROTOCOL_VERSION, 1)
        self.assertEqual(srv.MAX_DATAGRAM, 1400)
        self.assertEqual(srv.VIDEO_PAYLOAD, srv.MAX_DATAGRAM - srv.VIDEO_HEADER.size)

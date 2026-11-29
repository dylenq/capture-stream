"""Port handling: load_config and Streamer take ports as given; validate_config checks the control port."""
import os
import tempfile

from loader import StrictTestCase, load_module

srv = load_module("capture_streamd", "server/capture-streamd.py")


class PortsTest(StrictTestCase):
    def test_default_control_port(self):
        self.assertEqual(srv.DEFAULT_CONFIG["control_port"], 47100)

    def test_out_of_range_control_port_passes_through(self):
        # load_config is a plain loader; validate_config (run by main) rejects the port.
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "c.toml")
            with open(path, "w") as f:
                f.write("control_port = 99999\n")
            self.assertEqual(srv.load_config(path)["control_port"], 99999)

    def test_validate_config_rejects_bad_control_ports(self):
        for port in (0, 65536, "abc"):
            with self.subTest(port=port):
                config = dict(srv.DEFAULT_CONFIG, control_port=port)
                with self.assertRaises(srv.ConfigError):
                    srv.validate_config(config)

    def test_streamer_accepts_invalid_client_ports(self):
        # Streamer itself still accepts these; hello validation lives in parse_hello.
        streamer = srv.Streamer(srv.DEFAULT_CONFIG, srv.DEFAULT_CONFIG["modes"]["720p60"],
                                "127.0.0.1", 99999, -5)
        self.addCleanup(streamer.sock.close)
        self.assertEqual(streamer.video_addr, ("127.0.0.1", 99999))
        self.assertEqual(streamer.audio_addr, ("127.0.0.1", -5))

    def test_parse_hello_rejects_bad_client_ports(self):
        for key, value in (("video_port", 99999), ("audio_port", -5)):
            with self.subTest(key=key):
                request, error = srv.parse_hello({key: value}, srv.DEFAULT_CONFIG)
                self.assertIsNone(request)
                self.assertIn(key, error)

    def test_wire_constants(self):
        self.assertEqual(srv.PROTOCOL_VERSION, 1)
        self.assertEqual(srv.MAX_DATAGRAM, 1400)
        self.assertEqual(srv.VIDEO_PAYLOAD, srv.MAX_DATAGRAM - srv.VIDEO_HEADER.size)

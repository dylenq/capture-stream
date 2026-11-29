import os
import tempfile
import tomllib

from loader import StrictTestCase, load_module

srv = load_module("capture_streamd", "server/capture-streamd.py")


class LoadConfigTest(StrictTestCase):
    def write_toml(self, text):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        path = os.path.join(d.name, "config.toml")
        with open(path, "w") as f:
            f.write(text)
        return path

    def test_none_gives_defaults_copy(self):
        config = srv.load_config(None)
        self.assertEqual(config, srv.DEFAULT_CONFIG)
        self.assertIsNot(config, srv.DEFAULT_CONFIG)

    def test_missing_file_gives_defaults(self):
        config = srv.load_config("/nonexistent/capture-streamd.toml")
        self.assertEqual(config, srv.DEFAULT_CONFIG)
        self.assertIsNot(config, srv.DEFAULT_CONFIG)

    def test_file_overrides_key(self):
        config = srv.load_config(self.write_toml('video_device = "/dev/video9"\n'))
        self.assertEqual(config["video_device"], "/dev/video9")
        self.assertEqual(config["control_port"], 47100)

    def test_modes_table_replaces_builtins(self):
        # Pinned bug: SRV-08 will keep the built-in modes; update this test then.
        config = srv.load_config(self.write_toml("[modes.x]\nwidth = 640\nheight = 480\nfps = 30\n"))
        self.assertEqual(config["modes"], {"x": {"width": 640, "height": 480, "fps": 30}})
        # default_mode still names a mode that no longer exists.
        self.assertEqual(config["default_mode"], "720p60")
        self.assertNotIn(config["default_mode"], config["modes"])

    def test_bad_port_type_passes_through(self):
        # Pinned: SRV-03 will validate ports; update this test then.
        config = srv.load_config(self.write_toml('control_port = "abc"\n'))
        self.assertEqual(config["control_port"], "abc")

    def test_invalid_toml_raises(self):
        with self.assertRaises(tomllib.TOMLDecodeError):
            srv.load_config(self.write_toml("this is = = not toml\n"))

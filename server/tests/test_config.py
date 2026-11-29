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
        self.assertIsNot(config["modes"], srv.DEFAULT_CONFIG["modes"])

    def test_missing_file_gives_defaults(self):
        config = srv.load_config("/nonexistent/capture-streamd.toml")
        self.assertEqual(config, srv.DEFAULT_CONFIG)
        self.assertIsNot(config, srv.DEFAULT_CONFIG)
        self.assertIsNot(config["modes"], srv.DEFAULT_CONFIG["modes"])

    def test_file_overrides_key(self):
        config = srv.load_config(self.write_toml('video_device = "/dev/video9"\n'))
        self.assertEqual(config["video_device"], "/dev/video9")
        self.assertEqual(config["control_port"], 47100)

    def test_modes_table_merges_with_builtins(self):
        config = srv.load_config(self.write_toml("[modes.x]\nwidth = 640\nheight = 480\nfps = 30\n"))
        self.assertEqual(config["modes"]["x"], {"width": 640, "height": 480, "fps": 30})
        for name in ("720p60", "1080p30", "1080p60"):
            self.assertEqual(config["modes"][name], srv.DEFAULT_CONFIG["modes"][name])
        srv.validate_config(config)

    def test_same_name_overrides_only_that_mode(self):
        config = srv.load_config(self.write_toml("[modes.720p60]\nwidth = 640\nheight = 480\nfps = 30\n"))
        self.assertEqual(config["modes"]["720p60"], {"width": 640, "height": 480, "fps": 30})
        self.assertEqual(config["modes"]["1080p60"], srv.DEFAULT_CONFIG["modes"]["1080p60"])
        self.assertEqual(srv.DEFAULT_CONFIG["modes"]["720p60"], {"width": 1280, "height": 720, "fps": 60})

    def test_default_modes_never_aliased_or_mutated(self):
        before = {k: dict(v) for k, v in srv.DEFAULT_CONFIG["modes"].items()}
        config = srv.load_config(self.write_toml("[modes.x]\nwidth = 640\nheight = 480\nfps = 30\n"))
        self.assertIsNot(config["modes"], srv.DEFAULT_CONFIG["modes"])
        self.assertEqual(srv.DEFAULT_CONFIG["modes"], before)
        self.assertNotIn("x", srv.DEFAULT_CONFIG["modes"])

    def test_non_table_modes_passed_through(self):
        before = dict(srv.DEFAULT_CONFIG["modes"])
        config = srv.load_config(self.write_toml("modes = 5\n"))
        self.assertEqual(config["modes"], 5)
        self.assertEqual(srv.DEFAULT_CONFIG["modes"], before)
        with self.assertRaises(srv.ConfigError):
            srv.validate_config(config)

    def test_bad_port_type_passes_through(self):
        # load_config is a plain loader; main() calls validate_config, which rejects this.
        config = srv.load_config(self.write_toml('control_port = "abc"\n'))
        self.assertEqual(config["control_port"], "abc")

    def test_invalid_toml_raises(self):
        with self.assertRaises(tomllib.TOMLDecodeError):
            srv.load_config(self.write_toml("this is = = not toml\n"))


class ValidateConfigTest(StrictTestCase):
    def config(self, **over):
        config = srv.load_config(None)
        config.update(over)
        return config

    def bad(self, config):
        with self.assertRaises(srv.ConfigError):
            srv.validate_config(config)

    def test_defaults_valid(self):
        srv.validate_config(srv.DEFAULT_CONFIG)

    def test_bad_control_ports(self):
        for port in ["abc", True, False, 0, 65536, 99999, -1, 47100.0, None]:
            with self.subTest(port=port):
                self.bad(self.config(control_port=port))

    def test_good_control_port_bounds(self):
        for port in (1, 65535):
            srv.validate_config(self.config(control_port=port))

    def test_default_mode_undefined_or_wrong_type(self):
        for value in ["nope", [1], 5, None, {"a": 1}]:
            with self.subTest(value=value):
                self.bad(self.config(default_mode=value))

    def test_modes_not_a_table(self):
        for value in [5, "x", [1], None]:
            with self.subTest(value=value):
                self.bad(self.config(modes=value))

    def test_mode_entry_not_a_table(self):
        self.bad(self.config(modes={"720p60": 5}))

    def test_bad_mode_fields(self):
        base = {"width": 640, "height": 480, "fps": 30}
        rows = [{"width": 640.5}, {"fps": None}, {"width": True}, {"width": 159}, {"width": 4097},
                {"height": 159}, {"fps": 0}, {"fps": 241}, {"fps": "30"}]
        for row in rows:
            with self.subTest(row=row):
                self.bad(self.config(modes={"720p60": {**base, **row}}))
        missing = dict(base)
        del missing["fps"]
        self.bad(self.config(modes={"720p60": missing}))

    def test_string_keys_must_be_strings(self):
        for key in ("pre_start", "post_stop", "listen", "video_device", "audio_source"):
            for value in (123, True, None, ["a"], {"a": 1}):
                with self.subTest(key=key, value=value):
                    self.bad(self.config(**{key: value}))

    def test_string_keys_accept_strings(self):
        srv.validate_config(self.config(pre_start="true", post_stop="", listen="::", video_device="/dev/video2",
                                        audio_source="alsa_input"))

    def test_source_is_card_or_demo(self):
        for value in ("card", "demo"):
            srv.validate_config(self.config(source=value))
        for value in ("Card", "", "file", 1, None, ["demo"]):
            with self.subTest(value=value):
                self.bad(self.config(source=value))

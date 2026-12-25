"""parse_hello never raises and returns (request, None) or (None, message)."""
from loader import StrictTestCase, load_module

srv = load_module("capture_streamd", "server/capture-streamd.py")
CONFIG = srv.DEFAULT_CONFIG
PORT_ERR = "{} must be a whole number from 1 to 65535"
CUSTOM_ERR = "custom mode needs width/height 160-4096 and fps 1-240"


class ParseHelloTest(StrictTestCase):
    def test_empty_hello_gives_defaults(self):
        request, error = srv.parse_hello({}, CONFIG)
        self.assertIsNone(error)
        self.assertEqual(request, {"mode": CONFIG["modes"]["720p60"], "mode_name": "720p60",
                                   "video_port": 47101, "audio_port": 47102})

    def test_mode_null_and_empty_fall_back(self):
        for value in (None, ""):
            with self.subTest(value=value):
                request, error = srv.parse_hello({"mode": value}, CONFIG)
                self.assertIsNone(error)
                self.assertEqual(request["mode_name"], "720p60")

    def test_named_mode(self):
        request, _ = srv.parse_hello({"mode": "1080p30"}, CONFIG)
        self.assertEqual(request["mode"], CONFIG["modes"]["1080p30"])

    def test_bad_mode_types(self):
        for value in ([], {}, 4, True, 1.5, [1]):
            with self.subTest(value=value):
                self.assertEqual(srv.parse_hello({"mode": value}, CONFIG), (None, "mode must be a string"))

    def test_unknown_mode(self):
        self.assertEqual(srv.parse_hello({"mode": "4k"}, CONFIG), (None, "unknown mode 4k"))

    def test_bad_ports(self):
        values = [None, "47101", 47101.0, True, False, 0, 70000, 99999, -1, -5, float("inf"), float("nan"), 10**400]
        for key in ("video_port", "audio_port"):
            for value in values:
                with self.subTest(key=key, value=value):
                    self.assertEqual(srv.parse_hello({key: value}, CONFIG), (None, PORT_ERR.format(key)))

    def test_port_bounds_accepted(self):
        request, error = srv.parse_hello({"video_port": 1, "audio_port": 65535}, CONFIG)
        self.assertIsNone(error)
        self.assertEqual((request["video_port"], request["audio_port"]), (1, 65535))

    def test_custom_mode_ok_and_rounded(self):
        request, error = srv.parse_hello({"mode": "custom", "width": 161, "height": 721, "fps": 60}, CONFIG)
        self.assertIsNone(error)
        self.assertEqual(request["mode"], {"width": 160, "height": 720, "fps": 60})
        self.assertEqual(request["mode_name"], "custom")

    def test_custom_mode_hostile(self):
        inf, nan = float("inf"), float("nan")
        rows = [(inf, 720, 60), (nan, 720, 60), (1280.0, 720, 60), (True, 720, 60), ("1280", 720, 60),
                (10**400, 720, 60), (1280, 720, None), (1280, 720, 0), (1280, 720, 241), (159, 720, 60)]
        for w, h, fps in rows:
            with self.subTest(w=w, h=h, fps=fps):
                msg = {"mode": "custom", "width": w, "height": h, "fps": fps}
                self.assertEqual(srv.parse_hello(msg, CONFIG), (None, CUSTOM_ERR))

    def test_custom_mode_missing_fps(self):
        msg = {"mode": "custom", "width": 1280, "height": 720}
        self.assertEqual(srv.parse_hello(msg, CONFIG), (None, CUSTOM_ERR))

    def test_non_dict_hello(self):
        for msg in (None, [], "x", 5):
            with self.subTest(msg=msg):
                request, error = srv.parse_hello(msg, CONFIG)
                self.assertIsNone(request)
                self.assertIsInstance(error, str)

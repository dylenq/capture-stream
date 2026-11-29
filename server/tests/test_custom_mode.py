from loader import StrictTestCase, load_module

srv = load_module("capture_streamd", "server/capture-streamd.py")


def req(w, h, fps):
    return {"width": w, "height": h, "fps": fps}


class CustomModeTest(StrictTestCase):
    def test_odd_sizes_rounded_down(self):
        self.assertEqual(srv.custom_mode(req(161, 721, 60)), req(160, 720, 60))

    def test_even_sizes_unchanged(self):
        self.assertEqual(srv.custom_mode(req(1280, 720, 60)), req(1280, 720, 60))

    def test_boundaries_accepted(self):
        self.assertEqual(srv.custom_mode(req(160, 160, 1)), req(160, 160, 1))
        self.assertEqual(srv.custom_mode(req(4096, 4096, 240)), req(4096, 4096, 240))

    def test_out_of_range_rejected(self):
        for args in [(159, 720, 60), (4097, 720, 60), (1280, 159, 60), (1280, 4097, 60),
                     (1280, 720, 0), (1280, 720, 241)]:
            with self.subTest(args=args):
                self.assertIsNone(srv.custom_mode(req(*args)))

    def test_strings_and_floats_coerced(self):
        self.assertEqual(srv.custom_mode(req("1280", 720.9, "60")), req(1280, 720, 60))

    def test_missing_or_bad_fields_rejected(self):
        self.assertIsNone(srv.custom_mode({"width": 1280, "height": 720}))
        self.assertIsNone(srv.custom_mode({}))
        self.assertIsNone(srv.custom_mode(req("abc", 720, 60)))
        self.assertIsNone(srv.custom_mode(req(None, 720, 60)))

    def test_non_dict_rejected(self):
        self.assertIsNone(srv.custom_mode(None))
        self.assertIsNone(srv.custom_mode([1]))

    def test_nan_rejected(self):
        self.assertIsNone(srv.custom_mode(req(float("nan"), 720, 60)))

    def test_infinity_raises_today(self):
        # Pinned bug: SRV-03 (a malformed hello must not raise in the handler) will change
        # this to return None; update this test then.
        with self.assertRaises(OverflowError):
            srv.custom_mode(req(float("inf"), 720, 60))

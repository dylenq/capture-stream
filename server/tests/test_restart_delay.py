"""restart_delay: 1, 2, 4 seconds, then give up; only restarts inside the 60 s window count."""
from loader import StrictTestCase, load_module

srv = load_module("capture_streamd", "server/capture-streamd.py")


class RestartDelayTest(StrictTestCase):
    def test_rows(self):
        rows = [([], 100, 1.0), ([99], 100, 2.0), ([98, 99], 100, 4.0), ([97, 98, 99], 100, None),
                ([0, 1, 2], 100, 1.0), ([0, 50, 99], 100, 4.0)]
        for history, now, expected in rows:
            with self.subTest(history=history):
                self.assertEqual(srv.restart_delay(history, now), expected)

    def test_window_edge(self):
        self.assertEqual(srv.restart_delay([40], 100), 1.0)  # exactly 60 s old no longer counts
        self.assertEqual(srv.restart_delay([41], 100), 2.0)

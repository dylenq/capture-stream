"""A bad config stops the real script before it binds: exit status 2, one message line, no traceback."""
import os
import subprocess
import sys
import tempfile

from loader import ROOT, StrictTestCase, load_module

srv = load_module("capture_streamd", "server/capture-streamd.py")
SCRIPT = str(ROOT / "server" / "capture-streamd.py")


class StartupConfigTest(StrictTestCase):
    def run_script(self, text):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "config.toml")
            with open(path, "wb") as f:
                f.write(text if isinstance(text, bytes) else text.encode())
            proc = subprocess.run([sys.executable, SCRIPT, "--config", path],
                                  capture_output=True, text=True, timeout=20)
        return proc

    def assert_exit_2(self, text, message=None, prefix=None):
        proc = self.run_script(text)
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        lines = [ln for ln in proc.stderr.splitlines() if ln.startswith("capture-streamd: ")]
        self.assertEqual(len(lines), 1, proc.stderr)
        self.assertEqual(proc.stderr.splitlines()[-1], lines[0])
        if message is not None:
            self.assertEqual(lines[0], "capture-streamd: " + message)
        if prefix is not None:
            self.assertTrue(lines[0].startswith(prefix), lines[0])

    def test_undefined_default_mode(self):
        self.assert_exit_2('default_mode = "nope"\n', "default_mode 'nope' is not a defined mode")

    def test_control_port_string(self):
        self.assert_exit_2('control_port = "abc"\n', "control_port must be a whole number from 1 to 65535")

    def test_float_width(self):
        self.assert_exit_2("[modes.x]\nwidth = 640.5\nheight = 480\nfps = 30\n",
                           "mode x: width, height and fps must be whole numbers")

    def test_toml_syntax_error(self):
        self.assert_exit_2("this is = = not toml\n", prefix="capture-streamd: cannot parse ")

    def test_default_mode_not_a_string(self):
        self.assert_exit_2("default_mode = [1, 2]\n", "default_mode [1, 2] is not a defined mode")

    def test_modes_not_a_table(self):
        self.assert_exit_2("modes = 5\n", "modes must be a table of [modes.<name>] tables")

    def test_mode_entry_not_a_table(self):
        self.assert_exit_2("[modes]\nx = 5\n", "mode x: must be a table with width, height and fps")

    def test_hook_not_a_string(self):
        self.assert_exit_2("pre_start = 123\n", "pre_start must be a string")
        self.assert_exit_2("post_stop = [1]\n", "post_stop must be a string")

    def test_other_keys_wrong_type(self):
        self.assert_exit_2("listen = 5\n", "listen must be a string")
        self.assert_exit_2("video_device = 5\n", "video_device must be a string")
        self.assert_exit_2("audio_source = 5\n", "audio_source must be a string")

    def test_source_not_card_or_demo(self):
        self.assert_exit_2('source = "file"\n', 'source must be "card" or "demo"')

    def test_file_that_is_not_utf8(self):
        self.assert_exit_2(b'listen = "\xff\xfe"\n', prefix="capture-streamd: cannot parse ")

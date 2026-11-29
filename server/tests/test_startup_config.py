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
            with open(path, "w") as f:
                f.write(text)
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

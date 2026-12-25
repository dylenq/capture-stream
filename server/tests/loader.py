"""Test helpers: load hyphen-named scripts by path and fail tests that leak sockets or files."""
import gc
import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

_unraisable = []
sys.unraisablehook = lambda u: _unraisable.append(f"{u.exc_type.__name__}: {u.exc_value}")


def load_module(name, relpath):
    spec = importlib.util.spec_from_file_location(name, ROOT / relpath)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class StrictTestCase(unittest.TestCase):
    """Fails a test that leaks a socket or file (a ResourceWarning in a finalizer is otherwise ignored)."""

    def run(self, result=None):
        _unraisable.clear()
        super().run(result)
        gc.collect()
        if _unraisable and result is not None:
            result.addFailure(self, (AssertionError, AssertionError("leaked: " + "; ".join(_unraisable)), None))


class AsyncStrictTestCase(StrictTestCase, unittest.IsolatedAsyncioTestCase):
    """StrictTestCase must come first: its run() lets the async runner finish and close the loop,
    then checks for leaks."""

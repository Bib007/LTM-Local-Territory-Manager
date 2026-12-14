"""D20 tests with pinned A05 dependencies, not shipped in Desktop packages."""
import importlib.util
import sys
import unittest
from pathlib import Path

path = Path(__file__).resolve().parents[2] / "distrikt/tests/test_desktop_outbox.py"
spec = importlib.util.spec_from_file_location("d20_desktop_tests", path)
suite_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(suite_module)


def load_tests(loader, tests, pattern):
    if not suite_module.SUPPORTED:
        raise RuntimeError("D20 integration must run with pinned dependencies on Linux")
    return loader.loadTestsFromModule(suite_module)

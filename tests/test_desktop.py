"""Release workflow entry point: runs desktop lifecycle regression under test_desktop.py.

The GitHub workflow discovers tests by this filename, so keep a thin aggregator
that imports the existing lifecycle suite instead of duplicating the tests.
"""
import unittest

from tests.test_desktop_lifecycle import *  # noqa: F401,F403


if __name__ == "__main__":
    unittest.main(verbosity=2)

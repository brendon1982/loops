"""Tests for tool-result normalisation."""

import sys
import unittest
from pathlib import Path

# Allow running this module directly (`python tests/test_normalize.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ralph
from tests.network_guard import setUpModule, tearDownModule  # noqa: F401


class NormalizeTests(unittest.TestCase):
    def test_duration_is_ignored(self):
        raw = "exit_code: 0\r\nduration: 0.01s\r\noutput:\r\nsame"
        self.assertEqual(
            ralph.normalize_tool_result(raw),
            "exit_code: 0\noutput:\nsame",
        )


if __name__ == "__main__":
    unittest.main()

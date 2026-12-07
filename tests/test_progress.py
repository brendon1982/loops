"""Tests for PROGRESS.md updates on stuck iterations."""

import sys
import tempfile
import unittest
from pathlib import Path

# Allow running this module directly (`python tests/test_progress.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ralph
from tests.network_guard import setUpModule, tearDownModule  # noqa: F401


class ProgressTests(unittest.TestCase):
    def test_stuck_note_preserves_existing_content(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "PROGRESS.md"
            path.write_text("# Progress\n\nexisting\n", encoding="utf-8")
            ralph.append_stuck_note(
                path,
                2,
                "echo same",
                4,
                "exit_code: 0\nduration: 0.01s\noutput:\nsame",
            )
            text = path.read_text(encoding="utf-8")

        self.assertIn("existing", text)
        self.assertIn("## Stuck", text)
        self.assertIn("echo same", text)
        self.assertIn("exit_code: 0", text)
        self.assertNotIn("duration:", text)


if __name__ == "__main__":
    unittest.main()

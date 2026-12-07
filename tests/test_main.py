"""Tests for `ralph.main`: exit codes and blocked/complete output."""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# Allow running this module directly (`python tests/test_main.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ralph
from tests.network_guard import setUpModule, tearDownModule  # noqa: F401


class MainTests(unittest.TestCase):
    def test_repeated_stuck_exits_2(self):
        stuck = ralph.IterationResult(
            status="stuck",
            final="stuck: echo same",
            stuck_key="run_command\x00echo same",
            stuck_command="echo same",
            stuck_count=4,
            stuck_result="exit_code: 0\noutput:\nsame",
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            progress = root / "PROGRESS.md"
            progress.write_text("# Progress\n\nkeep\n", encoding="utf-8")
            output = io.StringIO()
            argv = [
                "ralph.py",
                "--workspace",
                str(root),
                "--max-iterations",
                "3",
                "--interval",
                "0",
            ]
            with mock.patch.object(ralph, "resolve_model", return_value="fake"), \
                    mock.patch.object(
                        ralph, "detect_shell",
                        return_value=(["bash"], "posix", "bash"),
                    ), \
                    mock.patch.object(ralph, "run_iteration", return_value=stuck), \
                    mock.patch.object(sys, "argv", argv), \
                    contextlib.redirect_stdout(output):
                code = ralph.main()
            text = progress.read_text(encoding="utf-8")

        self.assertEqual(code, 2)
        self.assertIn("BLOCKED: repeated stuck pattern", output.getvalue())
        self.assertIn("keep", text)
        self.assertIn("## Stuck", text)
        self.assertIn("## Blocked", text)

    def test_complete_exits_0(self):
        complete = ralph.IterationResult(
            status="complete",
            final="<promise>COMPLETE</promise>",
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            output = io.StringIO()
            argv = [
                "ralph.py",
                "--workspace",
                str(root),
                "--max-iterations",
                "2",
                "--interval",
                "0",
            ]
            with mock.patch.object(ralph, "resolve_model", return_value="fake"), \
                    mock.patch.object(
                        ralph, "detect_shell",
                        return_value=(["bash"], "posix", "bash"),
                    ), \
                    mock.patch.object(ralph, "run_iteration", return_value=complete), \
                    mock.patch.object(sys, "argv", argv), \
                    contextlib.redirect_stdout(output):
                code = ralph.main()

        self.assertEqual(code, 0)
        self.assertIn("goal complete", output.getvalue())


if __name__ == "__main__":
    unittest.main()

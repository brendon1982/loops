"""Tests for `ralph.main`: exit codes and blocked/complete output."""

import contextlib
import io
import os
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


class CliSettingsTests(unittest.TestCase):
    """The new tool settings must parse from flags and env vars."""

    def _parse(self, argv, env=None):
        from ralph import cli
        saved = {k: os.environ.get(k) for k in (
            "RALPH_MAX_TOKENS", "RALPH_POLL_INTERVAL",
            "RALPH_KILL_GRACE_TIMEOUT", "RALPH_TASKKILL_TIMEOUT",
            "RALPH_MAX_WRITE_SIZE", "RALPH_MAX_EDIT_HUNKS",
            "RALPH_SEARCH_SKIP_DIRS", "RALPH_SEARCH_CONTEXT_LINES",
            "RALPH_SEARCH_MAX_MATCHES", "RALPH_SEARCH_LINE_MAX_CHARS")}
        try:
            for key, value in (env or {}).items():
                os.environ[key] = value
            with mock.patch.object(sys, "argv", ["ralph.py"] + argv):
                return cli.parse_args()
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def test_defaults_match_the_hard_coded_values(self):
        args = self._parse([])
        self.assertEqual(args.max_tokens, 16384)
        self.assertEqual(args.poll_interval, 0.25)
        self.assertEqual(args.kill_grace_timeout, 5.0)
        self.assertEqual(args.taskkill_timeout, 10.0)
        self.assertEqual(args.max_write_size, 1_000_000)
        self.assertEqual(args.max_edit_hunks, 50)
        self.assertEqual(
            args.search_skip_dirs,
            ",".join(sorted([".git", "__pycache__", "node_modules"])))
        self.assertEqual(args.search_context_lines, 5)
        self.assertEqual(args.search_max_matches, 20)
        self.assertEqual(args.search_line_max_chars, 500)

    def test_flags_override_defaults(self):
        args = self._parse([
            "--max-tokens", "4096",
            "--poll-interval", "0.5",
            "--kill-grace-timeout", "2",
            "--taskkill-timeout", "3",
            "--max-write-size", "2048",
            "--max-edit-hunks", "7",
            "--search-skip-dirs", ".git,logs",
            "--search-context-lines", "2",
            "--search-max-matches", "5",
            "--search-line-max-chars", "120",
        ])
        self.assertEqual(args.max_tokens, 4096)
        self.assertEqual(args.poll_interval, 0.5)
        self.assertEqual(args.kill_grace_timeout, 2.0)
        self.assertEqual(args.taskkill_timeout, 3.0)
        self.assertEqual(args.max_write_size, 2048)
        self.assertEqual(args.max_edit_hunks, 7)
        self.assertEqual(args.search_skip_dirs, ".git,logs")
        self.assertEqual(args.search_context_lines, 2)
        self.assertEqual(args.search_max_matches, 5)
        self.assertEqual(args.search_line_max_chars, 120)

    def test_env_vars_override_defaults(self):
        args = self._parse([], env={
            "RALPH_MAX_TOKENS": "8192",
            "RALPH_POLL_INTERVAL": "0.1",
            "RALPH_KILL_GRACE_TIMEOUT": "1.5",
            "RALPH_TASKKILL_TIMEOUT": "2.5",
            "RALPH_MAX_WRITE_SIZE": "4096",
            "RALPH_MAX_EDIT_HUNKS": "3",
            "RALPH_SEARCH_SKIP_DIRS": "logs,tmp",
            "RALPH_SEARCH_CONTEXT_LINES": "1",
            "RALPH_SEARCH_MAX_MATCHES": "3",
            "RALPH_SEARCH_LINE_MAX_CHARS": "80",
        })
        self.assertEqual(args.max_tokens, 8192)
        self.assertEqual(args.poll_interval, 0.1)
        self.assertEqual(args.kill_grace_timeout, 1.5)
        self.assertEqual(args.taskkill_timeout, 2.5)
        self.assertEqual(args.max_write_size, 4096)
        self.assertEqual(args.max_edit_hunks, 3)
        self.assertEqual(args.search_skip_dirs, "logs,tmp")
        self.assertEqual(args.search_context_lines, 1)
        self.assertEqual(args.search_max_matches, 3)
        self.assertEqual(args.search_line_max_chars, 80)

    def test_out_of_range_values_are_rejected(self):
        cases = [
            (["--max-tokens", "0"], "--max-tokens"),
            (["--poll-interval", "0"], "--poll-interval"),
            (["--kill-grace-timeout", "-1"], "--kill-grace-timeout"),
            (["--taskkill-timeout", "0"], "--taskkill-timeout"),
            (["--max-write-size", "0"], "--max-write-size"),
            (["--max-edit-hunks", "0"], "--max-edit-hunks"),
            (["--search-context-lines", "-1"], "--search-context-lines"),
            (["--search-max-matches", "0"], "--search-max-matches"),
            (["--search-line-max-chars", "49"], "--search-line-max-chars"),
        ]
        for argv, flag in cases:
            with self.subTest(flag=flag):
                with self.assertRaises(SystemExit):
                    with contextlib.redirect_stderr(io.StringIO()):
                        self._parse(argv)

    def test_main_forwards_the_new_settings_to_run_iteration(self):
        complete = ralph.IterationResult(
            status="complete",
            final="<promise>COMPLETE</promise>",
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            argv = [
                "ralph.py",
                "--workspace", str(root),
                "--max-iterations", "1",
                "--interval", "0",
                "--max-tokens", "4096",
                "--poll-interval", "0.5",
                "--kill-grace-timeout", "2",
                "--taskkill-timeout", "3",
                "--max-write-size", "2048",
                "--max-edit-hunks", "7",
                "--search-skip-dirs", ".git,logs",
                "--search-context-lines", "2",
                "--search-max-matches", "5",
                "--search-line-max-chars", "120",
            ]
            with mock.patch.object(ralph, "resolve_model", return_value="fake"), \
                    mock.patch.object(
                        ralph, "detect_shell",
                        return_value=(["bash"], "posix", "bash"),
                    ), \
                    mock.patch.object(
                        ralph, "run_iteration", return_value=complete) as run, \
                    mock.patch.object(sys, "argv", argv), \
                    contextlib.redirect_stdout(io.StringIO()):
                ralph.main()
            kwargs = run.call_args.kwargs
            self.assertEqual(kwargs["max_tokens"], 4096)
            self.assertEqual(kwargs["poll_interval"], 0.5)
            self.assertEqual(kwargs["kill_grace_timeout"], 2.0)
            self.assertEqual(kwargs["taskkill_timeout"], 3.0)
            self.assertEqual(kwargs["max_write_size"], 2048)
            self.assertEqual(kwargs["max_edit_hunks"], 7)
            self.assertEqual(kwargs["search_skip_dirs"], ".git,logs")
            self.assertEqual(kwargs["search_context_lines"], 2)
            self.assertEqual(kwargs["search_max_matches"], 5)
            self.assertEqual(kwargs["search_line_max_chars"], 120)


if __name__ == "__main__":
    unittest.main()

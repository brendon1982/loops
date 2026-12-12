"""Unit tests for `tools/run_command.py`."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.run_command import run_command, shell_argv
from tools.test_tools_helpers import detect_test_shell


class RunCommandTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        self.shell, self.kind = detect_test_shell()

    def tearDown(self):
        self.temp.cleanup()

    def execute(self, command, timeout=30, max_output=8000):
        return run_command(command, self.workspace, self.shell, self.kind, timeout, max_output)

    def test_exit_code_and_output(self):
        result, code, elapsed, timed_out = self.execute("echo hello")
        self.assertEqual(code, 0)
        self.assertFalse(timed_out)
        self.assertIn("exit_code: 0", result)
        self.assertIn("hello", result)
        self.assertIn("duration:", result)

    def test_nonzero_exit_code(self):
        if self.kind == "cmd":
            result, code, _, _ = self.execute("cmd /c exit 3")
        else:
            result, code, _, _ = self.execute("exit 3")
        self.assertEqual(code, 3)
        self.assertIn("exit_code: 3", result)

    def test_empty_command(self):
        result, code, _, _ = self.execute("   ")
        self.assertEqual(result, "error: empty command")
        self.assertIsNone(code)

    def test_output_truncation(self):
        if self.kind == "cmd":
            command = "for /l %i in (1,1,200) do @echo line %i"
        else:
            command = "for i in $(seq 1 200); do echo line $i; done"
        result, code, _, _ = self.execute(command, max_output=500)
        self.assertEqual(code, 0)
        self.assertIn("output_truncated: true", result)
        self.assertIn("[output truncated]", result)
        self.assertLess(len(result), 2000)

    def test_timeout_kills_command(self):
        if self.kind == "cmd":
            command = "ping -n 10 127.0.0.1 >nul"
        else:
            command = "sleep 10"
        result, code, _, timed_out = self.execute(command, timeout=1)
        self.assertTrue(timed_out)
        self.assertIn("timed_out: true", result)

    def test_shell_argv(self):
        self.assertEqual(shell_argv(["bash"], "posix", "ls"), ["bash", "-c", "ls"])
        self.assertEqual(
            shell_argv(["cmd.exe"], "cmd", "dir"),
            ["cmd.exe", "/d", "/s", "/c", "dir"],
        )


if __name__ == "__main__":
    unittest.main()

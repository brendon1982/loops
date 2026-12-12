"""Unit tests for `tools/run_command.py`."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from unittest import mock

from tools.run_command import detect_shell, run_command, shell_argv
from tools.tools_helpers import detect_test_shell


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

    def test_shell_argv_powershell(self):
        self.assertEqual(
            shell_argv(["pwsh"], "powershell", "dir"),
            ["pwsh", "-NoProfile", "-NonInteractive", "-Command", "dir"],
        )


class DetectShellTests(unittest.TestCase):
    def test_override_pwsh_classifies_powershell(self):
        with mock.patch.dict("os.environ", {"RALPH_SHELL": "pwsh"}), \
                mock.patch("tools.run_command.shutil.which",
                           return_value="/fake/pwsh"):
            shell, kind, label = detect_shell()
        self.assertEqual(shell, ["/fake/pwsh"])
        self.assertEqual(kind, "powershell")
        self.assertEqual(label, "/fake/pwsh")

    def test_override_powershell_classifies_powershell(self):
        with mock.patch.dict("os.environ", {"RALPH_SHELL": "powershell"}), \
                mock.patch("tools.run_command.shutil.which",
                           return_value="/fake/powershell"):
            shell, kind, label = detect_shell()
        self.assertEqual(shell, ["/fake/powershell"])
        self.assertEqual(kind, "powershell")

    def test_override_cmd_classifies_cmd(self):
        with mock.patch.dict("os.environ", {"RALPH_SHELL": "cmd.exe"}), \
                mock.patch("tools.run_command.shutil.which",
                           return_value="C:\\Windows\\cmd.exe"):
            shell, kind, label = detect_shell()
        self.assertEqual(kind, "cmd")

    def test_override_bash_classifies_posix(self):
        with mock.patch.dict("os.environ", {"RALPH_SHELL": "bash"}), \
                mock.patch("tools.run_command.shutil.which",
                           return_value="/bin/bash"):
            shell, kind, label = detect_shell()
        self.assertEqual(kind, "posix")

    def test_windows_detects_powershell_when_git_bash_absent(self):
        def fake_which(name):
            if name == "pwsh":
                return "C:\\Program Files\\PowerShell\\pwsh.exe"
            return None

        with mock.patch("tools.run_command.os.name", "nt"), \
                mock.patch("tools.run_command.Path.is_file", return_value=False), \
                mock.patch("tools.run_command.shutil.which", side_effect=fake_which), \
                mock.patch.dict("os.environ", {}, clear=True):
            shell, kind, label = detect_shell()
        self.assertEqual(shell, ["C:\\Program Files\\PowerShell\\pwsh.exe"])
        self.assertEqual(kind, "powershell")
        self.assertEqual(label, "PowerShell")

    def test_windows_falls_back_to_cmd(self):
        with mock.patch("tools.run_command.os.name", "nt"), \
                mock.patch("tools.run_command.Path.is_file", return_value=False), \
                mock.patch("tools.run_command.shutil.which", return_value=None), \
                mock.patch.dict("os.environ", {"COMSPEC": "C:\\Windows\\cmd.exe"},
                                clear=True):
            shell, kind, label = detect_shell()
        self.assertEqual(shell, ["C:\\Windows\\cmd.exe"])
        self.assertEqual(kind, "cmd")

    def test_windows_prefers_git_bash_over_powershell(self):
        def fake_which(name):
            if name == "pwsh":
                return "C:\\pwsh.exe"
            return None

        with mock.patch("tools.run_command.os.name", "nt"), \
                mock.patch("tools.run_command.Path.is_file", return_value=True), \
                mock.patch("tools.run_command.shutil.which", side_effect=fake_which), \
                mock.patch.dict("os.environ", {}, clear=True):
            shell, kind, label = detect_shell()
        self.assertEqual(kind, "posix")
        self.assertEqual(label, "Git Bash")


if __name__ == "__main__":
    unittest.main()

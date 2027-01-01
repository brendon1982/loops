"""Unit tests for `tools/file_tools/run_command.py`."""

from ralphman.testing import bootstrap  # noqa: F401
import os
import sys
import tempfile
import unittest
from pathlib import Path

from unittest import mock

from tools.file_tools.run_command import (
    BASE_DESCRIPTION,
    build_shell_aware_description,
    detect_shell,
    run_command,
    shell_argv,
)

#: A resolved shell triple per invocation kind, exercising distinct
#: executable paths and human labels.
SHELL_TRIPLES = {
    "posix": (["/bin/bash"], "posix", "Git Bash"),
    "powershell": (["C:/pwsh.exe"], "powershell", "PowerShell"),
    "cmd": (["C:/Windows/cmd.exe"], "cmd", "cmd.exe"),
}
from tools.support.tools_helpers import detect_test_shell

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
        # Char-contract truncation via the shared hedge helper: the
        # output keeps a head third and a two-thirds tail, the middle
        # is omitted behind the marker, and the header names the cap.
        if self.kind == "cmd":
            command = "for /l %i in (1,1,200) do @echo line %i"
        else:
            command = "for i in $(seq 1 200); do echo line $i; done"
        result, code, _, _ = self.execute(command, max_output=500)
        self.assertEqual(code, 0)
        # Header names the truncation and the pre-truncation char
        # count (the cap's unit is characters, not bytes).
        self.assertIn("output_truncated: true (", result)
        self.assertRegex(result, r"output_truncated: true \(\d+ chars total\)")
        self.assertIn("chars omitted (maxOutput=500)", result)
        # The marker's omitted count is visible and positive.
        marker = result.split("... truncated: ", 1)[1]
        omitted = int(marker.split(" ", 1)[0])
        self.assertGreater(omitted, 0)
        # The head survives (first line) and the tail survives (the
        # newest line): tail-truncation alone would have dropped it.
        body = result.split("output:\n", 1)[1]
        # Newline-normalized: cmd emits \r\n, the seam logic uses \n.
        body = body.replace("\r\n", "\n")
        self.assertTrue(body.startswith("line 1\n"))
        self.assertTrue(body.rstrip().endswith("line 200"))

    @unittest.skipIf(os.name != "nt", "POSIX shells emit UTF-8 natively")
    def test_output_truncation_char_ceiling_not_bytes(self):
        # The cap counts CHARACTERS of the decoded output, not bytes.
        # The test shell here is cmd on code page 850, which cannot
        # emit non-ASCII, so this drives the Git Bash the production
        # detector would pick (same candidate list as detect_shell).
        bash = None
        for candidate in (
            Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
            / "Git/bin/bash.exe",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
            / "Git/bin/bash.exe",
            Path(os.environ.get("LOCALAPPDATA", ""))
            / "Programs/Git/bin/bash.exe",
        ):
            if candidate.is_file():
                bash = str(candidate)
                break
        if bash is None:
            self.skipTest("Git Bash not available")
        command = "for i in $(seq 1 300); do echo \u5b57; done"
        # 300 CJK chars + newlines = ~600 chars / ~900+ bytes: a 700
        # char ceiling does NOT cut (bytes would have), and a 500 char
        # ceiling cuts without splitting any multi-byte char.
        result_free, code, _, _ = run_command(
            command, self.workspace, [bash], "posix", 30, 700)
        self.assertEqual(code, 0)
        self.assertNotIn("output_truncated", result_free)
        self.assertEqual(result_free.count("\u5b57"), 300)
        result_capped, _, _, _ = run_command(
            command, self.workspace, [bash], "posix", 30, 500)
        self.assertIn("output_truncated: true", result_capped)
        self.assertNotIn("\ufffd", result_capped)  # no split multi-byte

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
                mock.patch("tools.file_tools.run_command.shutil.which",
                           return_value="/fake/pwsh"):
            shell, kind, label = detect_shell()
        self.assertEqual(shell, ["/fake/pwsh"])
        self.assertEqual(kind, "powershell")
        self.assertEqual(label, "/fake/pwsh")

    def test_override_powershell_classifies_powershell(self):
        with mock.patch.dict("os.environ", {"RALPH_SHELL": "powershell"}), \
                mock.patch("tools.file_tools.run_command.shutil.which",
                           return_value="/fake/powershell"):
            shell, kind, label = detect_shell()
        self.assertEqual(shell, ["/fake/powershell"])
        self.assertEqual(kind, "powershell")

    def test_override_cmd_classifies_cmd(self):
        with mock.patch.dict("os.environ", {"RALPH_SHELL": "cmd.exe"}), \
                mock.patch("tools.file_tools.run_command.shutil.which",
                           return_value="C:\\Windows\\cmd.exe"):
            shell, kind, label = detect_shell()
        self.assertEqual(kind, "cmd")

    def test_override_bash_classifies_posix(self):
        with mock.patch.dict("os.environ", {"RALPH_SHELL": "bash"}), \
                mock.patch("tools.file_tools.run_command.shutil.which",
                           return_value="/bin/bash"):
            shell, kind, label = detect_shell()
        self.assertEqual(kind, "posix")

    def test_windows_detects_powershell_when_git_bash_absent(self):
        def fake_which(name):
            if name == "pwsh":
                return "C:\\Program Files\\PowerShell\\pwsh.exe"
            return None

        with mock.patch("tools.file_tools.run_command.os.name", "nt"), \
                mock.patch("tools.file_tools.run_command.Path.is_file", return_value=False), \
                mock.patch("tools.file_tools.run_command.shutil.which", side_effect=fake_which), \
                mock.patch.dict("os.environ", {}, clear=True):
            shell, kind, label = detect_shell()
        self.assertEqual(shell, ["C:\\Program Files\\PowerShell\\pwsh.exe"])
        self.assertEqual(kind, "powershell")
        self.assertEqual(label, "PowerShell")

    def test_windows_falls_back_to_cmd(self):
        with mock.patch("tools.file_tools.run_command.os.name", "nt"), \
                mock.patch("tools.file_tools.run_command.Path.is_file", return_value=False), \
                mock.patch("tools.file_tools.run_command.shutil.which", return_value=None), \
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

        with mock.patch("tools.file_tools.run_command.os.name", "nt"), \
                mock.patch("tools.file_tools.run_command.Path.is_file", return_value=True), \
                mock.patch("tools.file_tools.run_command.shutil.which", side_effect=fake_which), \
                mock.patch.dict("os.environ", {}, clear=True):
            shell, kind, label = detect_shell()
        self.assertEqual(kind, "posix")
        self.assertEqual(label, "Git Bash")

class BuildShellAwareDescriptionTests(unittest.TestCase):
    """The description builder is pure and argument-driven."""

    def test_names_human_label_for_every_kind(self):
        for kind, (shell, actual_kind, label) in SHELL_TRIPLES.items():
            desc = build_shell_aware_description(shell, actual_kind, label)
            self.assertIn(label, desc, f"{kind} description omits label")

    def test_base_sentence_survives_unchanged(self):
        for _kind, (shell, actual_kind, label) in SHELL_TRIPLES.items():
            desc = build_shell_aware_description(shell, actual_kind, label)
            self.assertTrue(desc.startswith(BASE_DESCRIPTION))
            self.assertIn(
                "Run one non-interactive shell command in the workspace.",
                desc,
            )

    def test_invocation_clause_matches_real_argv(self):
        # The clause must convey what shell_argv actually produces:
        # assert against the real argv, not a restated literal.
        for kind, (shell, actual_kind, label) in SHELL_TRIPLES.items():
            argv = shell_argv(shell, actual_kind, "echo hi")
            flags = argv[len(shell):-1]
            self.assertTrue(flags, f"{kind}: shell_argv has no flags")
            desc = build_shell_aware_description(shell, actual_kind, label)
            self.assertIn(" ".join(flags), desc)
            # the command placeholder convention is quoted
            self.assertIn("<command>", desc)
            # every executable path is named in the clause
            self.assertIn(" ".join(shell), desc)

    def test_builder_is_pure(self):
        base = build_shell_aware_description(["/bin/bash"], "posix", "Git Bash")
        with mock.patch.dict(
            "os.environ", {"RALPH_SHELL": "C:\\Windows\\cmd.exe", "COMSPEC": "nope"}
        ):
            self.assertEqual(base, build_shell_aware_description(
                ["/bin/bash"], "posix", "Git Bash"))

if __name__ == "__main__":
    unittest.main()

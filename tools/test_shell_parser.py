"""Tests for Tree-sitter shell intent parsing.

Covers the posix/powershell Tree-sitter path in ``tools.intent.shell``
and the ``shell_kind`` threading through ``command_key``. The cmd.exe
text-based parser keeps its own coverage in ``tools/test_intent.py``.
"""

from __future__ import annotations

import unittest

from shared.duplicates import command_key
from tools.intent.shell import shell_intent
from tools.intent.shell_parser import (
    has_parse_errors,
    parse_shell_command,
    segments_from_tree,
)


class PipelineKeyingTests(unittest.TestCase):
    """Pipelines key on ALL segments, not just the first command."""

    def test_pipeline_includes_both_segments(self):
        key = shell_intent("cat foo.txt | grep hello", shell_kind="posix")
        self.assertIn("foo.txt", key)
        self.assertIn("hello", key)
        self.assertIn("+", key)

    def test_differing_pipeline_tails_differ(self):
        a = shell_intent("cat foo.txt | grep hello", shell_kind="posix")
        b = shell_intent("cat foo.txt | grep world", shell_kind="posix")
        self.assertNotEqual(a, b)

    def test_repeated_pipeline_is_stable(self):
        """Same pipeline repeated -> same key (the ladder must fire)."""
        keys = {
            shell_intent("cat foo.txt | grep hello", shell_kind="posix")
            for _ in range(5)
        }
        self.assertEqual(len(keys), 1)

    def test_powershell_pipeline_includes_both_segments(self):
        key = shell_intent(
            "Get-ChildItem *.txt | Select-String hello",
            shell_kind="powershell",
        )
        self.assertIn("Get-ChildItem", key)
        self.assertIn("Select-String", key)
        self.assertIn("+", key)

    def test_powershell_pipeline_order_does_not_matter(self):
        a = shell_intent(
            "Get-ChildItem *.txt | Select-String hello",
            shell_kind="powershell",
        )
        b = shell_intent(
            "Select-String hello | Get-ChildItem *.txt",
            shell_kind="powershell",
        )
        self.assertEqual(a, b)


class ChainKeyingTests(unittest.TestCase):
    """``&&``/``||``/``;`` chains produce sorted composite keys."""

    def test_posix_chain_sorted_composite(self):
        key = shell_intent("cat GOAL.md && ls tests", shell_kind="posix")
        self.assertEqual(key, "read:GOAL.md+read:tests")

    def test_posix_chain_order_does_not_matter(self):
        a = shell_intent("ls tests && cat GOAL.md", shell_kind="posix")
        b = shell_intent("cat GOAL.md && ls tests", shell_kind="posix")
        self.assertEqual(a, b)

    def test_posix_semicolon_chain(self):
        key = shell_intent("cat GOAL.md; ls", shell_kind="posix")
        self.assertEqual(key, "read:GOAL.md+read:ls")

    def test_posix_or_chain(self):
        key = shell_intent("pytest tests || git status", shell_kind="posix")
        self.assertIn("+", key)

    def test_powershell_chain(self):
        key = shell_intent("dir && echo hi", shell_kind="powershell")
        self.assertIn("+", key)

    def test_leading_cd_dropped_posix(self):
        key = shell_intent(
            "cd C:/systems/loops && cat GOAL.md", shell_kind="posix")
        self.assertEqual(key, "read:GOAL.md")


class ErrorFallbackTests(unittest.TestCase):
    """Unparseable commands produce a prefix key, not a crash."""

    def test_unterminated_quote_gives_prefix_key(self):
        key = shell_intent("cat foo.txt | grep 'unterminated",
                           shell_kind="posix")
        self.assertTrue(has_parse_errors(
            parse_shell_command("cat foo.txt | grep 'unterminated",
                                "posix")[1]))
        self.assertTrue(key.startswith("other:"))
        self.assertIn("cat foo.txt", key)

    def test_garbage_command_does_not_crash(self):
        key = shell_intent("&&& |||", shell_kind="posix")
        self.assertTrue(key.startswith("other:"))

    def test_segments_from_tree_none_on_error(self):
        parsed = parse_shell_command("echo 'oops", "posix")
        self.assertIsNone(segments_from_tree(parsed[1], "posix"))


class RedirectTests(unittest.TestCase):
    """Redirection targets classify as ``append``."""

    def test_posix_output_redirect(self):
        key = shell_intent("echo rule > style.css", shell_kind="posix")
        self.assertEqual(key, "append:style.css")

    def test_posix_heredoc_redirect(self):
        command = (
            "cat >> ralphman/static/css/components.css <<'EOF'\n"
            ".rule1 { color: red; }\n"
            "EOF"
        )
        key = shell_intent(command, shell_kind="posix")
        self.assertIn("ralphman/static/css/components.css", key)

    def test_powershell_output_redirect(self):
        key = shell_intent(
            "Get-Content foo.txt > out.txt", shell_kind="powershell")
        self.assertEqual(key, "append:out.txt")


class InlineScriptTests(unittest.TestCase):
    """``python -c`` inline scripts key on the file they mention."""

    def test_slice_rereads_collapse_posix(self):
        sigs = {
            shell_intent(
                f"python -c \"print(open('data.jsonl')"
                f".readlines()[{i}:{i+1}])\"",
                shell_kind="posix",
            )
            for i in range(5)
        }
        self.assertEqual(len(sigs), 1)
        self.assertIn("data.jsonl", sigs.pop())


class CmdFallbackTests(unittest.TestCase):
    """cmd.exe keeps the text-based parser (unchanged behaviour)."""

    def test_cmd_chain_uses_text_parser(self):
        self.assertEqual(
            shell_intent("dir /b && echo hello", shell_kind="cmd"),
            shell_intent("dir /b && echo hello"),
        )

    def test_cmd_pipeline_keys_on_first_command(self):
        # cmd keeps the old behaviour: pipelines key on the head only.
        self.assertEqual(
            shell_intent("cat GOAL.md | grep Ralph", shell_kind="cmd"),
            "read:GOAL.md",
        )

    def test_cmd_default_kind_is_cmd(self):
        self.assertEqual(
            shell_intent("cat src/app.py"),
            shell_intent("cat src/app.py", shell_kind="cmd"),
        )


class CommandKeyTests(unittest.TestCase):
    """``command_key`` threads ``shell_kind`` through to the intent."""

    def test_command_key_posix(self):
        self.assertEqual(
            command_key("run_command", {"command": "cat a.txt"},
                        shell_kind="posix"),
            "read:a.txt",
        )

    def test_command_key_powershell(self):
        key = command_key(
            "run_command",
            {"command": "Get-ChildItem *.txt | Select-String hello"},
            shell_kind="powershell",
        )
        self.assertIn("Get-ChildItem", key)
        self.assertIn("Select-String", key)

    def test_command_key_default_is_cmd(self):
        self.assertEqual(
            command_key("run_command", {"command": "cat a.txt"}),
            command_key("run_command", {"command": "cat a.txt"},
                        shell_kind="cmd"),
        )

    def test_command_key_non_run_command_ignores_shell_kind(self):
        self.assertEqual(
            command_key("read_file", {"path": "a.txt"}, shell_kind="posix"),
            command_key("read_file", {"path": "a.txt"}),
        )


class WrapperSegmentTests(unittest.TestCase):
    """A pipeline segment that is just ``env``/``sudo`` must not crash.

    The wrapper-stripping loop indexes ``tokens[0]``; without an
    emptiness guard a segment consisting solely of ``env``/``sudo``
    empties the token list and raises ``IndexError`` — which used to
    kill the whole loop run (the intent key is built before every
    ``run_command`` executes, regardless of the duplicate-detection
    setting).
    """

    def test_bare_env_segment_does_not_crash(self):
        # Regression proof: ``env`` as a pipeline segment (the shape a
        # real loop run emitted) raised IndexError before the guard.
        key = shell_intent("env | grep -i cargo", shell_kind="posix")
        self.assertTrue(key)

    def test_bare_env_and_sudo_segments_do_not_crash(self):
        for command in ("env", "sudo", "sudo env", "env sudo",
                        "cd /tmp && env | grep -i cargo"):
            with self.subTest(command=command):
                key = shell_intent(command, shell_kind="posix")
                self.assertTrue(key)


if __name__ == "__main__":
    unittest.main()

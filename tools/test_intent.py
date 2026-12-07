"""Unit tests for intent signatures (semantic duplicate detection)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.intent import intent_signature, shell_intent


class StructuredToolIntentTests(unittest.TestCase):
    def test_read_file(self):
        self.assertEqual(
            intent_signature("read_file", {"path": "src/app.py"}),
            "read:src/app.py",
        )

    def test_write_file_ignores_mode(self):
        self.assertEqual(
            intent_signature("write_file", {"path": "a.css", "mode": "append"}),
            intent_signature("write_file", {"path": "a.css", "mode": "create"}),
        )
        self.assertEqual(
            intent_signature("write_file", {"path": "a.css"}), "write:a.css"
        )

    def test_edit_file(self):
        self.assertEqual(
            intent_signature(
                "edit_file",
                {"path": "a.css", "edits": [{"find": "x", "replace": "y"}]},
            ),
            "edit:a.css",
        )

    def test_unknown_tool_falls_back(self):
        self.assertEqual(intent_signature("nope", {}), "other:nope")


class ShellIntentTests(unittest.TestCase):
    def test_read_commands(self):
        self.assertEqual(shell_intent("cat src/app.py"), "read:src/app.py")
        self.assertEqual(shell_intent("head -50 notes.md"), "read:notes.md")
        self.assertEqual(shell_intent("ls tests/"), "read:tests/")

    def test_write_commands(self):
        self.assertEqual(shell_intent("mkdir -p src/tools"), "write:src/tools")
        self.assertEqual(shell_intent("rm old.txt"), "write:old.txt")

    def test_append_commands(self):
        self.assertEqual(
            shell_intent("echo rule >> style.css"), "append:style.css"
        )
        self.assertEqual(shell_intent("tee -a log.txt"), "append:log.txt")

    def test_test_commands(self):
        self.assertEqual(shell_intent("python -m unittest test_ralph"), "test:test_ralph")
        self.assertEqual(shell_intent("pytest tools/test_tools.py"), "test:tools/test_tools.py")
        self.assertEqual(shell_intent("node ralphman/tests/run-all.js"), "test:ralphman/tests/run-all.js")

    def test_git_commands(self):
        self.assertEqual(shell_intent("git commit -m 'msg'"), "commit:repo")
        self.assertEqual(shell_intent("git status"), "read:repo")
        self.assertEqual(shell_intent("git log --oneline -5"), "read:repo")
        self.assertEqual(shell_intent("git push"), "other:repo")

    def test_env_prefix_stripped(self):
        self.assertEqual(shell_intent("FOO=1 cat a.txt"), "read:a.txt")

    def test_unparseable_falls_back_to_prefix(self):
        sig = shell_intent("some-weird-tool --flag value")
        self.assertTrue(sig.startswith("other:"))

    def test_css_append_runaway_collapses(self):
        """Run 204303: 178 'append one CSS rule' calls share one intent."""
        sigs = {
            shell_intent(f"cat >> ralphman/static/css/components.css <<'EOF'\n.rule{i} {{ color: red; }}\nEOF")
            for i in range(5)
        }
        # Heredoc bodies differ but the primary target is the same file.
        self.assertEqual(len(sigs), 1)
        self.assertIn("ralphman/static/css/components.css", sigs.pop())

    def test_slice_rereads_collapses(self):
        """Run 212117: re-reading slices of the same file share one intent."""
        sigs = {
            shell_intent(f"python -c \"print(open('data.jsonl').readlines()[{i}:{i+1}])\"")
            for i in range(5)
        }
        self.assertEqual(len(sigs), 1)


if __name__ == "__main__":
    unittest.main()

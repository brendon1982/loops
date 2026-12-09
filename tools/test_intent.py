"""Unit tests for intent signatures (semantic duplicate detection)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.intent import (  # noqa: E402
    board_intent,
    canonical_json,
    intent_signature,
    operation_key,
    shell_intent,
)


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


class OperationKeyTests(unittest.TestCase):
    """`operation_key` is the duplicate-detection key used by ralph.py."""

    def test_run_command_uses_intent_signature(self):
        args = {"command": "cat >> style.css <<'EOF'\n.a { color: red; }\nEOF"}
        self.assertEqual(
            operation_key("run_command", args),
            intent_signature("run_command", args),
        )

    def test_canonical_argument_order(self):
        """Key order in the argument dict must not change the key."""
        first = operation_key(
            "read_file", {"path": "a.txt", "start_line": 1, "end_line": 5}
        )
        second = operation_key(
            "read_file", {"end_line": 5, "start_line": 1, "path": "a.txt"}
        )
        self.assertEqual(first, second)
        self.assertTrue(first.startswith("read_file:"))
        self.assertNotEqual(first, "read_file")

    def test_canonical_json_format(self):
        text = canonical_json({"b": 1, "a": "\u00e9"})
        self.assertEqual(text, '{"a":"\u00e9","b":1}')

    def test_nested_edit_hunks(self):
        """Different hunks on the same path get different keys."""
        base = {"path": "app.py", "edits": [{"find": "x", "replace": "y"}]}
        other = {"path": "app.py", "edits": [{"find": "x", "replace": "z"}]}
        reordered = {
            "path": "app.py",
            "edits": [{"replace": "y", "find": "x"}],
        }
        self.assertNotEqual(operation_key("edit_file", base),
                            operation_key("edit_file", other))
        self.assertEqual(operation_key("edit_file", base),
                         operation_key("edit_file", reordered))

    def test_content_changes(self):
        first = operation_key(
            "write_file", {"path": "a.txt", "content": "hello", "mode": "create"}
        )
        second = operation_key(
            "write_file", {"path": "a.txt", "content": "world", "mode": "create"}
        )
        self.assertNotEqual(first, second)

    def test_equal_length_content_changes(self):
        """Same byte length, different content: still distinct keys."""
        first = operation_key(
            "write_file", {"path": "a.txt", "content": "AAAA", "mode": "create"}
        )
        second = operation_key(
            "write_file", {"path": "a.txt", "content": "BBBB", "mode": "create"}
        )
        self.assertEqual(len("AAAA"), len("BBBB"))
        self.assertNotEqual(first, second)

    def test_read_ranges_distinct(self):
        first = operation_key(
            "read_file", {"path": "a.txt", "start_line": 1, "end_line": 5}
        )
        second = operation_key(
            "read_file", {"path": "a.txt", "start_line": 6, "end_line": 10}
        )
        self.assertNotEqual(first, second)

    def test_css_appends_collapse_to_one_intent(self):
        """run_command keeps collapsing same-target appends to one key."""
        keys = {
            operation_key(
                "run_command",
                {
                    "command": (
                        "cat >> ralphman/static/css/components.css <<'EOF'\n"
                        f".rule{i} {{ color: red; }}\nEOF"
                    )
                },
            )
            for i in range(5)
        }
        self.assertEqual(len(keys), 1)
        self.assertIn("ralphman/static/css/components.css", keys.pop())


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


class BoardIntentTests(unittest.TestCase):
    """Board tool signatures: per-card and listing operations."""

    def test_per_card_tools_collapse_to_card_id(self):
        for name in ("board_read", "board_update", "board_delete",
                     "board_move", "board_history", "board_tag",
                     "board_link", "board_comment", "board_watch"):
            with self.subTest(tool=name):
                self.assertEqual(
                    intent_signature(name, {"card_id": "abc123"}),
                    "board:abc123",
                )

    def test_per_card_tools_ignore_other_arguments(self):
        first = intent_signature("board_update",
                                 {"card_id": "abc", "title": "x"})
        second = intent_signature("board_update",
                                  {"card_id": "abc", "column": "done"})
        self.assertEqual(first, second)
        self.assertEqual(first, "board:abc")

    def test_per_card_missing_card_id(self):
        self.assertEqual(intent_signature("board_read", {}),
                         "board:unknown")

    def test_listing_tools_use_column(self):
        self.assertEqual(
            intent_signature("board_list", {"column": "wip"}),
            "board:list:wip",
        )

    def test_listing_filter_precedence(self):
        self.assertEqual(
            board_intent("board_search", {"search": "crash", "column": "todo"}),
            "board:list:crash",
        )
        self.assertEqual(
            board_intent("board_query", {"query": "SELECT 1"}),
            "board:list:SELECT 1",
        )
        self.assertEqual(
            board_intent("board_search", {"tag": "urgent"}),
            "board:list:urgent",
        )

    def test_listing_without_filter_is_all(self):
        self.assertEqual(intent_signature("board_list", {}),
                         "board:list:all")
        self.assertEqual(intent_signature("board_stats", {}),
                         "board:list:all")
        self.assertEqual(intent_signature("board_events", {}),
                         "board:list:all")

    def test_board_create_is_listing(self):
        """board_create has no card_id yet: it is a listing-style intent."""
        self.assertEqual(intent_signature("board_create",
                                          {"column": "todo"}),
                         "board:list:todo")

    def test_operation_key_uses_board_signature(self):
        args = {"card_id": "abc123", "title": "x"}
        self.assertEqual(operation_key("board_update", args),
                         "board:abc123")
        other = {"card_id": "abc123", "column": "done"}
        self.assertEqual(operation_key("board_update", args),
                         operation_key("board_update", other))

    def test_operation_key_listing_collapses(self):
        first = operation_key("board_list", {"column": "wip"})
        second = operation_key("board_list", {"column": "wip", "limit": 5})
        self.assertEqual(first, second)
        self.assertEqual(first, "board:list:wip")

    def test_non_board_unknown_tool_still_falls_back(self):
        self.assertEqual(intent_signature("nope", {}), "other:nope")


if __name__ == "__main__":
    unittest.main()

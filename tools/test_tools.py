"""Unit tests for the tools in `tools/` (including `run_command`)."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.edit_file import edit_file
from tools.read_file import read_file
from tools.chat_registry import TOOLS, execute_tool, tool_metadata
from tools.loop_registry import TOOLS as LOOP_TOOLS
from tools.loop_registry import execute_tool as loop_execute_tool
from tools.review_registry import TOOLS as REVIEW_TOOLS
from tools.review_registry import execute_tool as review_execute_tool
from tools.run_command import run_command, shell_argv
from tools.write_file import write_file


def detect_test_shell():
    """Return (argv_list, kind) for a shell usable in tests."""
    if os.name == "nt":
        return [os.environ.get("COMSPEC", "cmd.exe")], "cmd"
    return ["/bin/sh"], "posix"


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


class ReadFileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        (self.workspace / "sample.txt").write_text(
            "line1\nline2\nline3\nline4\nline5\n", encoding="utf-8"
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_full_read(self):
        result = read_file("sample.txt", self.workspace)
        self.assertIn("lines: 1-5 of 5", result)
        self.assertIn("line3", result)

    def test_line_range(self):
        result = read_file("sample.txt", self.workspace, start_line=2, end_line=3)
        self.assertIn("lines: 2-3 of 5", result)
        self.assertIn("line2", result)
        self.assertNotIn("line1", result)
        self.assertNotIn("line4", result)

    def test_missing_file(self):
        result = read_file("nope.txt", self.workspace)
        self.assertIn("error: no such file", result)

    def test_path_escape_rejected(self):
        result = read_file("../outside.txt", self.workspace)
        self.assertIn("error: path escapes the workspace", result)

    def test_byte_cap_truncates(self):
        result = read_file("sample.txt", self.workspace, max_bytes=12)
        self.assertIn("truncated: true", result)
        body = result.split("content:\n", 1)[1]
        self.assertLessEqual(len(body.encode("utf-8")), 12)

    def test_empty_path(self):
        self.assertIn("error", read_file("", self.workspace))

    def test_default_max_bytes_flow_through(self):
        (self.workspace / "big.txt").write_text("A" * 500, encoding="utf-8")
        result = read_file("big.txt", self.workspace, default_max_bytes=100)
        self.assertIn("truncated: true (max_bytes=100)", result)
        body = result.split("content:\n", 1)[1]
        self.assertLessEqual(len(body.encode("utf-8")), 100)

    def test_explicit_max_bytes_overrides_default(self):
        (self.workspace / "big.txt").write_text("A" * 500, encoding="utf-8")
        result = read_file(
            "big.txt", self.workspace, max_bytes=50, default_max_bytes=100
        )
        self.assertIn("truncated: true (max_bytes=50)", result)


class WriteFileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_create(self):
        result = write_file("a.txt", "hello", self.workspace)
        self.assertIn("ok: wrote 5 bytes", result)
        self.assertEqual((self.workspace / "a.txt").read_text(), "hello")

    def test_create_overwrites(self):
        (self.workspace / "a.txt").write_text("old content", encoding="utf-8")
        write_file("a.txt", "new", self.workspace)
        self.assertEqual((self.workspace / "a.txt").read_text(), "new")

    def test_append(self):
        write_file("a.txt", "first\n", self.workspace)
        result = write_file("a.txt", "second\n", self.workspace, mode="append")
        self.assertIn("mode=append", result)
        self.assertEqual((self.workspace / "a.txt").read_text(), "first\nsecond\n")

    def test_creates_parent_directories(self):
        write_file("sub/dir/a.txt", "x", self.workspace)
        self.assertTrue((self.workspace / "sub" / "dir" / "a.txt").is_file())

    def test_invalid_mode(self):
        result = write_file("a.txt", "x", self.workspace, mode="nope")
        self.assertIn("error: mode", result)

    def test_path_escape_rejected(self):
        result = write_file("../evil.txt", "x", self.workspace)
        self.assertIn("error: path escapes the workspace", result)

    def test_max_write_size_default(self):
        from tools.write_file import DEFAULT_MAX_WRITE_SIZE
        result = write_file("a.txt", "x" * DEFAULT_MAX_WRITE_SIZE, self.workspace)
        self.assertIn("ok:", result)

    def test_max_write_size_rejects_oversized_content(self):
        result = write_file("a.txt", "x" * 101, self.workspace, max_write_size=100)
        self.assertIn("exceeds max_write_size (100 bytes)", result)
        self.assertFalse((self.workspace / "a.txt").is_file())

    def test_max_write_size_invalid_value(self):
        result = write_file("a.txt", "x", self.workspace, max_write_size=0)
        self.assertIn("error: max_write_size must be at least 1", result)


class EditFileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        (self.workspace / "f.txt").write_text(
            "alpha\nbeta\ngamma\n", encoding="utf-8"
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_single_hunk(self):
        result = edit_file("f.txt", [{"find": "beta", "replace": "BETA"}], self.workspace)
        self.assertIn("ok: applied 1 edit", result)
        self.assertEqual(
            (self.workspace / "f.txt").read_text(), "alpha\nBETA\ngamma\n"
        )

    def test_multiple_hunks_in_order(self):
        result = edit_file(
            "f.txt",
            [
                {"find": "alpha", "replace": "one"},
                {"find": "gamma", "replace": "three"},
            ],
            self.workspace,
        )
        self.assertIn("applied 2 edit", result)
        self.assertEqual(
            (self.workspace / "f.txt").read_text(), "one\nbeta\nthree\n"
        )

    def test_find_not_found_is_atomic(self):
        result = edit_file(
            "f.txt",
            [{"find": "alpha", "replace": "x"}, {"find": "missing", "replace": "y"}],
            self.workspace,
        )
        self.assertIn("error: edit 1 find text not found", result)
        self.assertEqual((self.workspace / "f.txt").read_text(), "alpha\nbeta\ngamma\n")

    def test_ambiguous_find_is_atomic(self):
        (self.workspace / "f.txt").write_text("dup\ndup\n", encoding="utf-8")
        result = edit_file("f.txt", [{"find": "dup", "replace": "x"}], self.workspace)
        self.assertIn("matches 2 times", result)
        self.assertEqual((self.workspace / "f.txt").read_text(), "dup\ndup\n")

    def test_missing_file(self):
        result = edit_file("nope.txt", [{"find": "a", "replace": "b"}], self.workspace)
        self.assertIn("error: no such file", result)

    def test_empty_edits(self):
        result = edit_file("f.txt", [], self.workspace)
        self.assertIn("error", result)

    def test_max_hunks_rejects_too_many_edits(self):
        edits = [
            {"find": "alpha", "replace": "one"},
            {"find": "gamma", "replace": "three"},
        ]
        result = edit_file("f.txt", edits, self.workspace, max_hunks=1)
        self.assertIn("2 hunks exceeds max_hunks (1)", result)
        self.assertEqual((self.workspace / "f.txt").read_text(), "alpha\nbeta\ngamma\n")

    def test_max_hunks_invalid_value(self):
        result = edit_file(
            "f.txt", [{"find": "a", "replace": "b"}], self.workspace, max_hunks=0
        )
        self.assertIn("error: max_hunks must be at least 1", result)


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        self.shell, self.kind = detect_test_shell()

    def tearDown(self):
        self.temp.cleanup()

    def execute(self, name, arguments, max_output=8000):
        return execute_tool(
            name,
            arguments,
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.kind,
            timeout=30,
            max_output=max_output,
        )

    def test_all_tools_registered(self):
        names = [spec["function"]["name"] for spec in TOOLS]
        self.assertEqual(
            names,
            ["run_command", "read_file", "write_file", "edit_file",
             "search_file",
             "goal_list", "goal_read", "goal_create", "goal_update",
             "goal_delete", "goal_move", "board_history",
             "goal_events", "board_stats", "board_query",
             "board_search", "goal_tag", "goal_link",
             "goal_comment", "goal_watch",
             "feature_create", "feature_list", "feature_read",
             "feature_update", "feature_delete", "feature_pipeline",
             "pipeline_events", "feature_watch", "chat_rename",
             "compact"],
        )

    def test_dispatch_run_command(self):
        outcome = self.execute("run_command", {"command": "echo hi"})
        self.assertEqual(outcome.exit_code, 0)
        self.assertIn("hi", outcome.result)
        self.assertEqual(outcome.metadata["tool"], "run_command")

    def test_dispatch_read_file(self):
        (self.workspace / "a.txt").write_text("data\n", encoding="utf-8")
        outcome = self.execute("read_file", {"path": "a.txt"})
        self.assertIn("data", outcome.result)
        self.assertEqual(outcome.metadata["path"], "a.txt")

    def test_dispatch_read_file_uses_max_output_as_default_cap(self):
        (self.workspace / "big.txt").write_text("B" * 500, encoding="utf-8")
        outcome = execute_tool(
            "read_file",
            {"path": "big.txt"},
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.kind,
            timeout=30,
            max_output=100,
        )
        self.assertIn("truncated: true (max_bytes=100)", outcome.result)

    def test_dispatch_search_file(self):
        (self.workspace / "a.txt").write_text(
            "one\ntwo needle here\nfour\n", encoding="utf-8")
        outcome = self.execute("search_file", {"pattern": "needle"})
        self.assertIn("matches: 1 of 1", outcome.result)

    def test_dispatch_search_file_forwards_settings(self):
        """The search settings kwargs are forwarded into search_file."""
        (self.workspace / "a.txt").write_text(
            "one\ntwo needle here\nfour\n", encoding="utf-8")
        outcome = execute_tool(
            "search_file",
            {"pattern": "needle"},
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.kind,
            timeout=30,
            max_output=8000,
            search_context_lines=1,
            search_max_matches=1,
            search_line_max_chars=50,
            search_skip_dirs=[".git"],
        )
        # default_context_lines=1 replaces the module constant (5).
        self.assertIn("matches: 1 of 1", outcome.result)
        self.assertIn("1: one", outcome.result)
        self.assertIn("2: two needle here", outcome.result)
        self.assertIn("3: four", outcome.result)
        self.assertNotIn("4: ", outcome.result)

    def test_dispatch_search_file_skip_dirs_excluded(self):
        """search_skip_dirs excludes those directories from recursion."""
        (self.workspace / "a.txt").write_text("needle here\n", encoding="utf-8")
        skip = self.workspace / "skipme"
        skip.mkdir()
        (skip / "b.txt").write_text("needle there\n", encoding="utf-8")
        outcome = execute_tool(
            "search_file",
            {"pattern": "needle"},
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.kind,
            timeout=30,
            max_output=8000,
            search_skip_dirs=["skipme"],
        )
        self.assertIn("a.txt", outcome.result)
        self.assertNotIn("b.txt", outcome.result)
        self.assertEqual(outcome.command, "search_file needle")
        self.assertEqual(outcome.metadata["tool"], "search_file")
        self.assertEqual(outcome.metadata["pattern"], "needle")

    def test_dispatch_search_file_respects_max_output_budget(self):
        # The `max_output` setting is threaded into search_file as its
        # byte budget: a tiny setting truncates even a small match set.
        (self.workspace / "a.txt").write_text(
            "one\ntwo needle here\nfour\n", encoding="utf-8")
        outcome = self.execute(
            "search_file", {"pattern": "needle"}, max_output=100
        )
        self.assertIn("output truncated at 100 bytes", outcome.result)
        self.assertLessEqual(len(outcome.result.encode("utf-8")), 100)

    def test_dispatch_search_file_large_max_output_not_capped(self):
        # A large `max_output` setting raises the budget with no hidden
        # ceiling: the full result comes back.
        (self.workspace / "a.txt").write_text(
            "one\ntwo needle here\nfour\n", encoding="utf-8")
        outcome = self.execute(
            "search_file", {"pattern": "needle"}, max_output=1_000_000
        )
        self.assertNotIn("truncated at", outcome.result)
        self.assertIn("two needle here", outcome.result)

    def test_dispatch_write_file(self):
        outcome = self.execute(
            "write_file", {"path": "a.txt", "content": "x", "mode": "create"}
        )
        self.assertIn("ok:", outcome.result)
        self.assertTrue((self.workspace / "a.txt").is_file())

    def test_dispatch_edit_file(self):
        (self.workspace / "a.txt").write_text("old\n", encoding="utf-8")
        outcome = self.execute(
            "edit_file",
            {"path": "a.txt", "edits": [{"find": "old", "replace": "new"}]},
        )
        self.assertIn("ok:", outcome.result)
        self.assertEqual((self.workspace / "a.txt").read_text(), "new\n")

    def test_unknown_tool(self):
        outcome = self.execute("nope", {})
        self.assertIn("error: unknown tool", outcome.result)

    def test_dispatch_write_file_respects_max_write_size(self):
        outcome = execute_tool(
            "write_file",
            {"path": "big.txt", "content": "x" * 200, "mode": "create"},
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.kind,
            timeout=30,
            max_output=8000,
            max_write_size=100,
        )
        self.assertIn("exceeds max_write_size (100 bytes)", outcome.result)
        self.assertFalse((self.workspace / "big.txt").is_file())

    def test_dispatch_edit_file_respects_max_hunks(self):
        (self.workspace / "a.txt").write_text("old\nold2\n", encoding="utf-8")
        outcome = execute_tool(
            "edit_file",
            {
                "path": "a.txt",
                "edits": [
                    {"find": "old", "replace": "new"},
                    {"find": "old2", "replace": "new2"},
                ],
            },
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.kind,
            timeout=30,
            max_output=8000,
            max_hunks=1,
        )
        self.assertIn("exceeds max_hunks (1)", outcome.result)
        self.assertEqual((self.workspace / "a.txt").read_text(), "old\nold2\n")

    def test_dispatch_run_command_poll_interval_smoke(self):
        outcome = execute_tool(
            "run_command",
            {"command": "echo hi"},
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.kind,
            timeout=30,
            max_output=8000,
            poll_interval=0.01,
        )
        self.assertEqual(outcome.exit_code, 0)
        self.assertIn("hi", outcome.result)

    def test_tool_metadata(self):
        meta = tool_metadata("run_command", {"command": " ls "})
        self.assertEqual(meta["command"], "ls")
        meta = tool_metadata("read_file", {"path": "x.txt"})
        self.assertEqual(meta["path"], "x.txt")
        meta = tool_metadata("search_file", {"pattern": "needle",
                                             "path": "tools"})
        self.assertEqual(meta["pattern"], "needle")
        self.assertEqual(meta["path"], "tools")
        self.assertEqual(meta["label"], "search_file needle in tools")
        meta = tool_metadata("search_file", {"pattern": "needle"})
        self.assertEqual(meta["label"], "search_file needle")

    def test_board_path_keyword_accepted_and_ignored_by_existing_tools(self):
        """The new ``board_path`` kwarg must not change existing dispatch."""
        outcome = execute_tool(
            "read_file",
            {"path": "missing.txt"},
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.kind,
            timeout=30,
            max_output=8000,
            board_path=str(self.workspace / "board.db"),
        )
        self.assertIn("error", outcome.result)

    def test_board_tool_dispatch_resolves_board_path(self):
        """Implemented board tools run against the resolved board path."""
        outcome = execute_tool(
            "goal_list",
            {},
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.kind,
            timeout=30,
            max_output=8000,
            board_path=str(self.workspace / "custom" / "board.db"),
        )
        # An empty board lists every column with no goals.
        self.assertIn("backlog (0):", outcome.result)
        self.assertEqual(outcome.metadata["tool"], "goal_list")
        expected = os.path.normpath(
            os.path.join(str(self.workspace), "custom", "board.db"))
        self.assertEqual(outcome.metadata["board_path"], expected)

    def test_board_tool_dispatch_default_board_path(self):
        outcome = execute_tool(
            "goal_read",
            {"goal_id": "abc"},
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.kind,
            timeout=30,
            max_output=8000,
        )
        expected = os.path.normpath(os.path.join(
            str(self.workspace), "ralphman", "data", "board.db"))
        self.assertEqual(outcome.metadata["board_path"], expected)

    def test_board_tool_metadata_labels(self):
        meta = tool_metadata("goal_read", {"goal_id": "abc123"})
        self.assertEqual(meta["label"], "goal_read abc123")
        meta = tool_metadata("goal_list", {"column": "wip"})
        self.assertEqual(meta["label"], "goal_list wip")
        meta = tool_metadata("board_stats", {})
        self.assertEqual(meta["label"], "board_stats")
        meta = tool_metadata("goal_create", {"title": "Fix SSE dedupe"})
        self.assertEqual(meta["label"], 'goal_create "Fix SSE dedupe"')
        meta = tool_metadata("goal_move", {"goal_id": "abc", "column": "todo"})
        self.assertEqual(meta["label"], "goal_move abc -> todo")


class RegistrySplitTests(unittest.TestCase):
    """The chat and loop registries expose the same API but different sets."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        self.shell, self.kind = detect_test_shell()

    def tearDown(self):
        self.temp.cleanup()

    def _dispatch(self, execute, name, arguments, **kwargs):
        return execute(
            name,
            arguments,
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.kind,
            timeout=30,
            max_output=8000,
            **kwargs,
        )

    def test_chat_registry_exposes_core_and_board_tools(self):
        names = [spec["function"]["name"] for spec in TOOLS]
        self.assertEqual(
            names,
            ["run_command", "read_file", "write_file", "edit_file",
             "search_file",
             "goal_list", "goal_read", "goal_create", "goal_update",
             "goal_delete", "goal_move", "board_history",
             "goal_events", "board_stats", "board_query",
             "board_search", "goal_tag", "goal_link",
             "goal_comment", "goal_watch",
             "feature_create", "feature_list", "feature_read",
             "feature_update", "feature_delete", "feature_pipeline",
             "pipeline_events", "feature_watch", "chat_rename",
             "compact"],
        )

    def test_loop_registry_exposes_core_tools(self):
        names = [spec["function"]["name"] for spec in LOOP_TOOLS]
        self.assertEqual(
            names,
            ["run_command", "read_file", "write_file", "edit_file",
             "search_file"]
        )

    def test_review_registry_exposes_exactly_the_core_tools(self):
        """The review registry (goal 13) is core tools only: no board
        tools, no progress_update."""
        names = [spec["function"]["name"] for spec in REVIEW_TOOLS]
        self.assertEqual(
            names,
            ["run_command", "read_file", "write_file", "edit_file",
             "search_file"]
        )

    def test_review_registry_does_not_share_the_tools_list_object(self):
        self.assertIsNot(TOOLS, REVIEW_TOOLS)
        self.assertIsNot(LOOP_TOOLS, REVIEW_TOOLS)

    def test_board_and_progress_tools_not_visible_in_review_registry(self):
        """Board tools and progress_update are unknown in the review
        registry even though the dispatch branches exist."""
        from tools.core import BOARD_TOOLS

        for name in sorted(BOARD_TOOLS | {"progress_update"}):
            outcome = self._dispatch(review_execute_tool, name, {})
            self.assertIn("error: unknown tool", outcome.result)
            self.assertEqual(outcome.metadata["tool"], name)

    def test_core_tools_dispatch_in_review_registry(self):
        outcome = self._dispatch(
            review_execute_tool, "run_command", {"command": "echo hi"})
        self.assertEqual(outcome.exit_code, 0)
        self.assertIn("hi", outcome.result)

    def test_registries_do_not_share_the_tools_list_object(self):
        self.assertIsNot(TOOLS, LOOP_TOOLS)

    def test_board_tool_not_visible_in_loop_registry(self):
        """A tool registered in the chat registry is not visible in the loop."""
        from tools.core import BOARD_TOOLS

        for name in sorted(BOARD_TOOLS):
            loop_outcome = self._dispatch(loop_execute_tool, name, {})
            self.assertIn("error: unknown tool", loop_outcome.result)
            self.assertEqual(loop_outcome.metadata["tool"], name)

    def test_board_tool_dispatch_works_in_chat_registry(self):
        """The chat registry routes board names to the board branch."""
        outcome = self._dispatch(
            execute_tool, "goal_list", {},
            board_path=str(self.workspace / "custom" / "board.db"),
        )
        self.assertIn("backlog (0):", outcome.result)
        self.assertEqual(outcome.metadata["tool"], "goal_list")

    def test_core_tools_dispatch_in_both_registries(self):
        for execute in (execute_tool, loop_execute_tool):
            outcome = self._dispatch(execute, "run_command", {"command": "echo hi"})
            self.assertEqual(outcome.exit_code, 0)
            self.assertIn("hi", outcome.result)

    def test_board_path_plumbing_in_both_registries(self):
        """``board_path`` is accepted by both registries' execute_tool."""
        for execute in (execute_tool, loop_execute_tool):
            outcome = self._dispatch(
                execute, "read_file", {"path": "missing.txt"},
                board_path=str(self.workspace / "board.db"),
            )
            self.assertIn("error", outcome.result)


if __name__ == "__main__":
    unittest.main()

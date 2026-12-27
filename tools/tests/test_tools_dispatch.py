"""Dispatch and metadata tests for the chat tool registry."""

import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401,E402

from tools.chat_support.chat_registry import TOOLS, execute_tool, tool_metadata
from tools.support.tools_helpers import detect_test_shell
from tools.support.db_template import (
    BoardToolTemplateMixin,
    ShellDetectionMixin,
)
import ralphman.events_log as events_log_pkg
import events_log as events_log_top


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
             "code_outline", "code_symbol_at", "code_search_def",
             "code_search_node", "code_edit_node", "code_wrap_node",
             "goal_list", "goal_read", "goal_create", "goal_update",
             "goal_delete", "goal_move", "goal_stop",
             "board_history", "goal_events", "board_stats",
             "board_query",
             "board_search", "goal_tag", "goal_link",
             "goal_comment", "goal_watch",
             "feature_create", "feature_list", "feature_read",
             "feature_update", "feature_delete", "feature_stop",
             "feature_link", "feature_watch", "chat_rename",
             "set_workspace_scope", "compact", "read_skill",
             "subagent", "subagent_transcript",
             "browser_navigate", "browser_click", "browser_click_at",
             "browser_drag", "browser_scroll", "browser_resize",
             "browser_type",
             "browser_press_key",
             "browser_evaluate",
             "browser_screenshot", "browser_release",
             "browser_status"],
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

    def test_dispatch_read_image(self):
        png = (b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
        (self.workspace / "pic.png").write_bytes(png)
        outcome = self.execute("read_image", {"path": "pic.png"})
        self.assertIn("mime: image/png", outcome.result)
        self.assertEqual(outcome.command, "read_image pic.png")
        self.assertEqual(outcome.metadata["tool"], "read_image")
        self.assertEqual(outcome.metadata["path"], "pic.png")
        self.assertEqual(len(outcome.images), 1)
        self.assertEqual(outcome.images[0]["name"], "pic.png")
        self.assertEqual(outcome.images[0]["mime"], "image/png")

    def test_dispatch_read_image_forwards_size_limit(self):
        png = (b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
        (self.workspace / "pic.png").write_bytes(png)
        outcome = execute_tool(
            "read_image",
            {"path": "pic.png"},
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.kind,
            timeout=30,
            max_output=8000,
            read_image_max_size=10,
        )
        self.assertIn("error:", outcome.result)
        self.assertIn("exceeds", outcome.result)
        self.assertIsNone(outcome.images)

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
        meta = tool_metadata("read_image", {"path": "pic.png"})
        self.assertEqual(meta["path"], "pic.png")
        self.assertEqual(meta["label"], "read_image pic.png")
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


class _RecordingStore:
    """Fake board store recording the ``chat_id`` the dispatch forwards."""

    def __init__(self):
        self.card_kwargs = None
        self.feature_kwargs = None

    def create_card(self, title, **kwargs):
        self.card_kwargs = {"title": title, **kwargs}
        return {"id": "card-1", "goal_db": None, "title": title,
                "description": "", "column": "backlog", "position": 0,
                "created": "2026-01-01T00:00:00", "updated": None,
                "workspace": None, "instance": None, "feature_id": None}

    def create_feature(self, title, **kwargs):
        self.feature_kwargs = {"title": title, **kwargs}
        return {"id": "feature-1", "title": title, "description": "",
                "status": "draft", "created": "2026-01-01T00:00:00",
                "updated": None}


class CreateChatIdDispatchTests(unittest.TestCase):
    """The dispatcher forwards ``chat_id`` to the two create tools."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        self.shell, self.kind = detect_test_shell()
        self.store = _RecordingStore()

    def tearDown(self):
        self.temp.cleanup()

    def dispatch(self, name, arguments, chat_id=None):
        with unittest.mock.patch(
                "tools.core.dispatch.get_board_store",
                return_value=self.store):
            return execute_tool(
                name,
                arguments,
                workspace=self.workspace,
                shell=self.shell,
                shell_kind=self.kind,
                timeout=30,
                max_output=8000,
                board_path=str(self.workspace / "board.db"),
                chat_id=chat_id,
            )

    def test_goal_create_chat_id_reaches_store(self):
        self.dispatch("goal_create",
                      {"title": "G", "feature_id": "f-1"},
                      chat_id="chat-42")
        self.assertEqual(self.store.card_kwargs["chat_id"], "chat-42")

    def test_feature_create_chat_id_reaches_store(self):
        self.dispatch("feature_create", {"title": "F"},
                      chat_id="chat-42")
        self.assertEqual(self.store.feature_kwargs["chat_id"], "chat-42")

    def test_without_chat_id_none_reaches_store(self):
        self.dispatch("goal_create",
                      {"title": "G", "feature_id": "f-1"})
        self.assertIsNone(self.store.card_kwargs["chat_id"])
        self.dispatch("feature_create", {"title": "F"})
        self.assertIsNone(self.store.feature_kwargs["chat_id"])


class CreateChatIdDurableEventTests(BoardToolTemplateMixin,
                                    ShellDetectionMixin, unittest.TestCase):
    """End-to-end: dispatch with ``chat_id`` stamps durable rows.

    A ``goal_create`` / ``feature_create`` call routed through the
    dispatcher with a ``chat_id`` results in a durable
    ``card_created`` / ``feature_created`` row carrying ``chatId``.
    The default event log is pointed at the sandboxed board db on
    every ``events_log`` module alias (they hold separate defaults).
    """

    def setUp(self):
        super().setUp()
        self.log = events_log_top.EventLog(self.board_path,
                                           journal_mode="OFF")
        for module in (events_log_top, events_log_pkg):
            module.set_default_log(self.log)

    def tearDown(self):
        for module in (events_log_top, events_log_pkg):
            module.set_default_log(None)
        super().tearDown()

    def dispatch(self, name, arguments, chat_id=None):
        return execute_tool(
            name,
            arguments,
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.kind,
            timeout=30,
            max_output=8000,
            board_path=self.board_path,
            chat_id=chat_id,
        )

    def test_goal_create_dispatch_chat_id_durable_row(self):
        self.dispatch("feature_create", {"title": "Parent"})
        feature_id = self.store.list_features()[0]["id"]
        outcome = self.dispatch(
            "goal_create", {"title": "G", "feature_id": feature_id},
            chat_id="chat-42")
        self.assertIn("created goal:", outcome.result)
        rows = self.log.read_events("dispatch-chat-id", channel="board")
        created = [row for row in rows if row["type"] == "card_created"]
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0]["payload"]["chatId"], "chat-42")

    def test_feature_create_dispatch_chat_id_durable_row(self):
        outcome = self.dispatch("feature_create", {"title": "F"},
                                chat_id="chat-7")
        self.assertIn("created feature:", outcome.result)
        rows = self.log.read_events("dispatch-chat-id", channel="board")
        created = [row for row in rows if row["type"] == "feature_created"]
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0]["payload"]["chatId"], "chat-7")

    def test_goal_create_without_chat_id_publishes_no_chat_id(self):
        self.dispatch("feature_create", {"title": "Parent"})
        feature_id = self.store.list_features()[0]["id"]
        outcome = self.dispatch(
            "goal_create", {"title": "G", "feature_id": feature_id})
        self.assertIn("created goal:", outcome.result)
        rows = self.log.read_events("dispatch-chat-id", channel="board")
        created = [row for row in rows if row["type"] == "card_created"]
        self.assertEqual(len(created), 1)
        self.assertNotIn("chatId", created[0]["payload"])


if __name__ == "__main__":
    unittest.main()

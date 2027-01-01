#!/usr/bin/env python3
"""Tool-dispatch tests for the chat engine (ralphman/chat_engine.py):
tool call execution and persistence, settings plumbing into
``execute_tool``, the duplicate-call ladder, and the tool registry the
model sees.

Split out of the former ``test_chat_engine.py`` (goal: split by area).
Shared fixtures live in ``chat_engine_helpers.py``.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_engine_tools -v
"""

import json
import os
import sys
import tempfile
import unittest


# Per-module guards (network + chat-store flush), installed below.
# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401
from ralphman.shared import chat_store_guard, network_guard


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import ralphman.chat_engine
chat_engine = ralphman.chat_engine  # noqa: F811
from ralphman.tests.chat_engine_helpers import (
    SETTINGS,
    TEST_POLL_INTERVAL,
    ChatEngineTestCase,
    fake_chat_fn,
)
import ralphman.paths  # (the server board path the tools receive)
paths = ralphman.paths  # noqa: F811


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]


class ChatEngineToolDispatchTest(ChatEngineTestCase):

    def test_tool_call_is_executed_and_appended(self):
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call1",
                "type": "function",
                "function": {"name": "write_file",
                             "arguments": '{"path": "note.txt", "content": "hi"}'},
            }]},
            {"content": "done"},
        ]
        chat_fn, calls = fake_chat_fn(responses)
        result = self._turn(chat_fn)
        self.assertEqual(result["reply"], "done")
        messages = self.store.list_messages(self.chat["id"])
        roles = [m["role"] for m in messages]
        self.assertEqual(roles, ["user", "assistant", "tool", "assistant"])
        tool_message = messages[2]
        self.assertEqual(tool_message["tool_call_id"], "call1")
        with open(os.path.join(self.tmpdir, "note.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "hi")
        # The tool result must be sent back to the model.
        tool_sent = [m for m in calls["messages"] if m["role"] == "tool"]
        self.assertEqual(len(tool_sent), 1)

    def test_new_setting_kwargs_flow_to_chat_fn_and_tools(self):
        # max_tokens must reach chat_fn; the five tool knobs must reach
        # execute_tool (verified via a max_write_size rejection).
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call1",
                "type": "function",
                "function": {"name": "write_file",
                             "arguments": '{"path": "big.txt", "content": "%s"}' % ("x" * 200)},
            }]},
            {"content": "done"},
        ]
        calls = {"count": 0, "kwargs": []}

        def chat_fn(base_url, api_key, model, messages, **kwargs):
            calls["count"] += 1
            calls["kwargs"].append(kwargs)
            return responses[min(calls["count"] - 1, len(responses) - 1)]

        result = chat_engine.run_chat_turn(
            store=self.store,
            chat_id=self.chat["id"],
            user_text="hello",
            settings=SETTINGS,
            workspace=self.tmpdir,
            shell=self.shell,
            shell_kind=self.shell_kind,
            command_timeout=30,
            chat_fn=chat_fn,
            max_tokens=4096,
            poll_interval=TEST_POLL_INTERVAL,
            kill_grace_timeout=2.0,
            taskkill_timeout=3.0,
            max_write_size=100,
            max_edit_hunks=5,
        )
        self.assertEqual(result["reply"], "done")
        self.assertEqual(calls["kwargs"][0].get("max_tokens"), 4096)
        messages = self.store.list_messages(self.chat["id"])
        tool_messages = [m for m in messages if m["role"] == "tool"]
        self.assertEqual(len(tool_messages), 1)
        self.assertIn("exceeds max_write_size (100 bytes)", tool_messages[0]["content"])
        self.assertFalse(os.path.exists(os.path.join(self.tmpdir, "big.txt")))

    def test_read_image_max_size_setting_reaches_execute_tool(self):
        # ``read_image_max_size`` (bytes) must reach execute_tool as the
        # read_image size cap, verified via an oversize rejection.
        png = (b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
        with open(os.path.join(self.tmpdir, "pic.png"), "wb") as fh:
            fh.write(png)
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call1",
                "type": "function",
                "function": {"name": "read_image",
                             "arguments": '{"path": "pic.png"}'},
            }]},
            {"content": "done"},
        ]
        chat_fn, _calls = fake_chat_fn(responses)
        result = chat_engine.run_chat_turn(
            store=self.store,
            chat_id=self.chat["id"],
            user_text="hello",
            settings=SETTINGS,
            workspace=self.tmpdir,
            shell=self.shell,
            shell_kind=self.shell_kind,
            command_timeout=30,
            chat_fn=chat_fn,
            poll_interval=TEST_POLL_INTERVAL,
            read_image_max_size=10,
        )
        self.assertEqual(result["reply"], "done")
        messages = self.store.list_messages(self.chat["id"])
        tool_messages = [m for m in messages if m["role"] == "tool"]
        self.assertEqual(len(tool_messages), 1)
        self.assertIn("exceeds", tool_messages[0]["content"])
        self.assertIn("limit", tool_messages[0]["content"])

    def test_board_query_limit_setting_reaches_execute_tool(self):
        # ``query_limit`` must reach execute_tool as the board_query
        # default row cap: seed 5 cards, run a turn with query_limit=2,
        # and assert the tool result reports limit=2 and truncation.
        # The seeded board is the sandboxed SERVER board path (the one
        # the dispatched tools receive), not a workspace-relative one.
        from ralphman.board import BoardStore
        board_path = paths.BOARD_DB_FILE
        board = BoardStore(board_path=board_path)
        for i in range(5):
            board.create_card("Card %d" % i, feature_id=_fid(board))
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call1",
                "type": "function",
                "function": {"name": "board_query",
                             "arguments": json.dumps({
                                 "db": "board",
                                 "sql": "SELECT id FROM cards"})},
            }]},
            {"content": "done"},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        result = self._turn(chat_fn, query_limit=2)
        self.assertEqual(result["reply"], "done")
        tool_messages = [m for m in self.store.list_messages(self.chat["id"])
                         if m["role"] == "tool"]
        self.assertEqual(len(tool_messages), 1)
        self.assertIn("query ok (2 row(s), truncated, limit=2)",
                      tool_messages[0]["content"])
        self.assertIn("... truncated: more rows exist (limit=2)",
                      tool_messages[0]["content"])

    def test_board_search_limit_setting_reaches_execute_tool(self):
        # ``search_limit`` must reach execute_tool as the board_search
        # default card cap: seed 5 matching cards, run a turn with
        # search_limit=2, and assert the tool result reports limit=2.
        # The seeded board is the sandboxed SERVER board path (the one
        # the dispatched tools receive), not a workspace-relative one.
        from ralphman.board import BoardStore
        board_path = paths.BOARD_DB_FILE
        board = BoardStore(board_path=board_path)
        for i in range(5):
            board.create_card("Widget %d" % i,
                              description="needle %d" % i, feature_id=_fid(board))
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call1",
                "type": "function",
                "function": {"name": "board_search",
                             "arguments": json.dumps({"query": "needle"})},
            }]},
            {"content": "done"},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        result = self._turn(chat_fn, search_limit=2)
        self.assertEqual(result["reply"], "done")
        tool_messages = [m for m in self.store.list_messages(self.chat["id"])
                         if m["role"] == "tool"]
        self.assertEqual(len(tool_messages), 1)
        self.assertIn("search ok (2 goal(s), truncated, limit=2)",
                      tool_messages[0]["content"])
        self.assertIn("... truncated: more matches exist (limit=2)",
                      tool_messages[0]["content"])

    def test_result_ceiling_setting_reaches_execute_tool(self):
        # The cross-tool result ceiling must reach execute_tool through
        # the turn's settings: the engine builds its tool-policy chain
        # (ResultCeilingPolicy) from the toolPolicy block, so seed
        # rows rendering over a small ceiling, run a turn, and assert
        # the persisted tool result is hedge-truncated (head AND tail
        # kept, marker between, total within the ceiling).
        from ralphman.board import BoardStore
        board = BoardStore(board_path=paths.BOARD_DB_FILE)
        feature_id = _fid(board)
        for i in range(50):
            board.create_card("Card %03d %s" % (i, "x" * 600),
                              feature_id=feature_id)
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call1",
                "type": "function",
                "function": {"name": "goal_list",
                             "arguments": json.dumps({"limit": 50})},
            }]},
            {"content": "done"},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        ceiling = 2000
        result = self._turn(chat_fn, settings=dict(
            SETTINGS, toolPolicy={"resultCeiling": {"chars": ceiling}}))
        self.assertEqual(result["reply"], "done")
        tool_messages = [m for m in self.store.list_messages(self.chat["id"])
                         if m["role"] == "tool"]
        self.assertEqual(len(tool_messages), 1)
        content = tool_messages[0]["content"]
        self.assertIn(
            "chars omitted (toolPolicy.resultCeiling.chars=%d)" % ceiling,
            content)
        # Retained content fits the ceiling; the marker line adds its
        # own length on top (the helper's documented bound).
        self.assertLessEqual(
            len(content) - len(
                "\n... truncated: 0 chars omitted "
                "(toolPolicy.resultCeiling.chars=%d) ...\n" % ceiling),
            ceiling)
        # Hedge: the head (column header) and the tail (newest seeded
        # row) both survive around the marker.
        self.assertTrue(content.startswith("backlog"))
        self.assertIn("Card 049", content)

    def test_board_tools_stay_server_scoped_while_chat_is_scoped(self):
        # A chat scoped to another directory must not drag the board
        # tools with it: board dispatch receives the server board path
        # explicitly, so a board_query against the server board (seeded
        # via the sandboxed server path) still sees the seeded rows
        # even though the turn's file roots are elsewhere.
        import shutil
        from ralphman.board import BoardStore
        board = BoardStore(board_path=paths.BOARD_DB_FILE)
        board.create_card("Server-scoped card", feature_id=_fid(board))
        scoped_dir = tempfile.mkdtemp()
        try:
            self.store.set_scoped_root(self.chat["id"], scoped_dir)
            responses = [
                {"content": "", "tool_calls": [{
                    "id": "call1",
                    "type": "function",
                    "function": {"name": "board_query",
                                 "arguments": json.dumps({
                                     "db": "board",
                                     "sql": "SELECT title FROM cards"})},
                }]},
                {"content": "done"},
            ]
            chat_fn, _ = fake_chat_fn(responses)
            result = self._turn(chat_fn)
            self.assertEqual(result["reply"], "done")
            tool_messages = [m for m in self.store.list_messages(self.chat["id"])
                             if m["role"] == "tool"]
            self.assertEqual(len(tool_messages), 1)
            self.assertIn("Server-scoped card", tool_messages[0]["content"])
        finally:
            shutil.rmtree(scoped_dir, ignore_errors=True)

    def test_distinct_tool_rounds_are_not_limited(self):
        # The chat must not cap the number of tool-call rounds: a turn with
        # more than the old limit (8) of *distinct* tool rounds must still
        # complete.
        rounds = 20
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call%d" % i,
                "type": "function",
                "function": {"name": "read_file",
                             "arguments": '{"path": "missing%d.txt"}' % i},
            }]} for i in range(rounds)
        ] + [{"content": "finally done"}]
        chat_fn, calls = fake_chat_fn(responses)
        result = self._turn(chat_fn)
        self.assertEqual(result["reply"], "finally done")
        self.assertEqual(calls["count"], rounds + 1)
        messages = self.store.list_messages(self.chat["id"])
        tool_messages = [m for m in messages if m["role"] == "tool"]
        self.assertEqual(len(tool_messages), rounds)

    def test_invalid_tool_arguments_produce_error_result(self):
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call1",
                "type": "function",
                "function": {"name": "read_file", "arguments": "not json"},
            }]},
            {"content": "sorry"},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        result = self._turn(chat_fn)
        self.assertEqual(result["reply"], "sorry")
        messages = self.store.list_messages(self.chat["id"])
        self.assertIn("not valid JSON", messages[2]["content"])

    def test_api_call_carries_full_chat_tool_registry(self):
        # Regression test for the original bug: the chat used to call
        # ``ralph.chat``, which hardcoded the core-only loop tool list,
        # so the model never saw the board tools. The engine must pass
        # ``tools=TOOLS`` from ``tools.chat_support.chat_registry`` (all tools,
        # board, feature, watch, chat_rename, and browser tools
        # included) on every model call.
        from tools.chat_support.chat_registry import TOOLS
        seen = []

        def chat_fn(base_url, api_key, model, messages, **kwargs):
            seen.append(kwargs.get("tools"))
            return {"content": "ok"}

        self._turn(chat_fn)
        self.assertEqual(len(seen), 1)
        # turn.py passes the internal specs; the derivation to the
        # API-bound schema happens inside shared.api_client.chat. The
        # only spec that differs from the registry is compact: the
        # turn swaps in the mode-selected copy whose summary
        # parameter carries the resolved cap (default here). On top
        # of the registry list the turn appends the parameterless
        # ``context_window_stats`` spec (shared.context_stats).
        from ralphman.shared.context_stats import CONTEXT_WINDOW_STATS_TOOL_SPEC
        expected = []
        for spec in TOOLS:
            if spec.get("function", {}).get("name") == "compact":
                from tools.chat_support.compact import compact_spec_for
                spec = compact_spec_for("strip")
            expected.append(spec)
        expected.append(CONTEXT_WINDOW_STATS_TOOL_SPEC)
        self.assertEqual(seen[0], expected)
        self.assertEqual(len(TOOLS), 53)
        names = [tool["function"]["name"] for tool in TOOLS]
        self.assertIn("subagent_transcript", names)
        self.assertIn("goal_list", names)
        self.assertIn("goal_create", names)
        self.assertIn("goal_stop", names)
        self.assertIn("feature_create", names)
        self.assertIn("feature_link", names)
        self.assertIn("feature_watch", names)
        self.assertIn("run_command", names)
        self.assertIn("chat_rename", names)
        self.assertIn("compact", names)
        self.assertIn("read_skill", names)
        self.assertIn("browser_navigate", names)
        self.assertIn("browser_release", names)


if __name__ == "__main__":
    unittest.main()

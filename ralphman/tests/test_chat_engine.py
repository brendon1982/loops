#!/usr/bin/env python3
"""Unit tests for the chat engine (ralphman/chat_engine.py).

The model is faked via the ``chat_fn`` injection point; tool execution
uses the real chat tool registry (``tools.chat_registry``) against a
temporary workspace.

Run with:  python -m unittest ralphman.tests.test_chat_engine -v
"""

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import chat_engine  # noqa: E402
from chats import ChatStore  # noqa: E402

SETTINGS = {
    "model": "test-model",
    "baseUrl": "http://127.0.0.1:8080/v1",
    "maxIterations": 100,
    "maxSteps": 250,
    "progressSteps": 5,
    "commandTimeout": 120,
    "maxOutput": 102400,
    "contextWindow": 128000,
    "interval": 1,
    "verbose": True,
}


#: Subprocess poll interval for tests. Production uses 0.25s; tests run
#: fake chat functions and instant tool calls, so a small value keeps the
#: suite fast without changing what is asserted.
TEST_POLL_INTERVAL = 0.01


def fake_chat_fn(responses):
    """Build a chat_fn that returns the given responses in order."""
    calls = {"count": 0, "messages": [], "all_messages": []}

    def chat_fn(base_url, api_key, model, messages, **kwargs):
        calls["count"] += 1
        # Snapshot: the engine mutates the list between calls.
        calls["messages"] = list(messages)
        calls["all_messages"].append(list(messages))
        return responses[min(calls["count"] - 1, len(responses) - 1)]

    return chat_fn, calls


class ChatEngineTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.store = ChatStore(os.path.join(self.tmpdir, "chats.db"))
        self.chat = self.store.create_chat("Engine")
        self.shell = ["sh", "-c"] if os.name != "nt" else ["cmd", "/c"]
        self.shell_kind = "posix" if os.name != "nt" else "cmd"

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _turn(self, chat_fn, text="hello", **overrides):
        kwargs = {
            "store": self.store,
            "chat_id": self.chat["id"],
            "user_text": text,
            "settings": SETTINGS,
            "workspace": self.tmpdir,
            "shell": self.shell,
            "shell_kind": self.shell_kind,
            "command_timeout": 30,
            "max_output": 102400,
            "chat_fn": chat_fn,
            # Tests use fake chat_fn and instant tool calls, so the
            # production subprocess poll cadence only adds latency.
            "poll_interval": TEST_POLL_INTERVAL,
        }
        kwargs.update(overrides)
        return chat_engine.run_chat_turn(**kwargs)

    def test_plain_reply_is_stored(self):
        chat_fn, _ = fake_chat_fn([{"content": "hi there"}])
        result = self._turn(chat_fn)
        self.assertEqual(result["reply"], "hi there")
        messages = self.store.list_messages(self.chat["id"])
        self.assertEqual([m["role"] for m in messages],
                         ["user", "assistant"])
        self.assertEqual(messages[0]["content"], "hello")
        self.assertEqual(messages[1]["content"], "hi there")

    def test_usage_is_stored_on_assistant_messages(self):
        """Goal 47: usage from the model call is persisted on the message."""
        usage = {"prompt_tokens": 50, "completion_tokens": 10,
                 "total_tokens": 60}
        responses = [
            {"content": "", "tool_calls": [
                {"id": "c1", "type": "function",
                 "function": {"name": "run_command",
                              "arguments": '{"command": "echo hi"}'}},
            ], "usage": usage},
            {"content": "done", "usage": usage},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        self._turn(chat_fn)
        messages = self.store.list_messages(self.chat["id"])
        assistants = [m for m in messages if m["role"] == "assistant"]
        self.assertEqual(len(assistants), 2)
        for message in assistants:
            self.assertEqual(message["usage"], usage)

    def test_missing_usage_stores_nothing(self):
        """Goal 47: a fake without usage stores no usage key at all."""
        chat_fn, _ = fake_chat_fn([{"content": "hi there"}])
        self._turn(chat_fn)
        messages = self.store.list_messages(self.chat["id"])
        assistant = [m for m in messages if m["role"] == "assistant"][0]
        self.assertNotIn("usage", assistant)

    def test_context_usage_event_after_each_model_call(self):
        """Goal 48: every model call with usage publishes context_usage."""
        usage = {"prompt_tokens": 42133, "completion_tokens": 512,
                 "total_tokens": 42645}
        responses = [
            {"content": "", "tool_calls": [
                {"id": "c1", "type": "function",
                 "function": {"name": "run_command",
                              "arguments": '{"command": "echo hi"}'}},
            ], "usage": usage},
            {"content": "done", "usage": usage},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        events = []
        self._turn(chat_fn,
                   emit=lambda event_type, payload: events.append(
                       (event_type, payload)))
        usage_events = [p for t, p in events if t == "context_usage"]
        # One event per model call within the turn (the series is the point).
        self.assertEqual(len(usage_events), 2)
        for payload in usage_events:
            self.assertEqual(payload, {
                "chatId": self.chat["id"],
                "promptTokens": 42133,
                "completionTokens": 512,
                "contextWindow": 128000,
                "percent": 33,
            })

    def test_context_usage_uses_the_settings_window(self):
        """Goal 48: the window comes from the settings dict."""
        usage = {"prompt_tokens": 1000, "completion_tokens": 10}
        chat_fn, _ = fake_chat_fn([{"content": "ok", "usage": usage}])
        events = []
        settings = dict(SETTINGS, contextWindow=2000)
        self._turn(chat_fn,
                   settings=settings,
                   emit=lambda event_type, payload: events.append(
                       (event_type, payload)))
        usage_events = [p for t, p in events if t == "context_usage"]
        self.assertEqual(len(usage_events), 1)
        self.assertEqual(usage_events[0]["contextWindow"], 2000)
        self.assertEqual(usage_events[0]["percent"], 50)

    def test_no_context_usage_event_without_usage(self):
        """Goal 48: a fake without usage publishes nothing."""
        chat_fn, _ = fake_chat_fn([{"content": "hi there"}])
        events = []
        self._turn(chat_fn,
                   emit=lambda event_type, payload: events.append(
                       (event_type, payload)))
        self.assertNotIn("context_usage", [t for t, _ in events])

    def test_system_prompt_is_sent_first(self):
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn)
        self.assertEqual(calls["messages"][0]["role"], "system")
        self.assertIn("RalphMan chat", calls["messages"][0]["content"])

    def test_configured_system_prompt_is_sent_first(self):
        settings = dict(SETTINGS, chatSystemPrompt="You are a pirate.")
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        chat_engine.run_chat_turn(
            store=self.store,
            chat_id=self.chat["id"],
            user_text="hello",
            settings=settings,
            workspace=self.tmpdir,
            shell=self.shell,
            shell_kind=self.shell_kind,
            command_timeout=30,
            max_output=102400,
            chat_fn=chat_fn,
        )
        self.assertEqual(calls["messages"][0]["role"], "system")
        # The configured prompt leads; the chat context line (goal 5)
        # is appended after it.
        self.assertTrue(calls["messages"][0]["content"].startswith(
            "You are a pirate."))
        self.assertIn('Current chat: "Engine"', calls["messages"][0]["content"])

    def test_blank_system_prompt_setting_falls_back_to_default(self):
        settings = dict(SETTINGS, chatSystemPrompt="   ")
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        chat_engine.run_chat_turn(
            store=self.store,
            chat_id=self.chat["id"],
            user_text="hello",
            settings=settings,
            workspace=self.tmpdir,
            shell=self.shell,
            shell_kind=self.shell_kind,
            command_timeout=30,
            max_output=102400,
            chat_fn=chat_fn,
        )
        self.assertIn("RalphMan chat", calls["messages"][0]["content"])

    def test_system_prompt_mentions_compact_tool(self):
        # Goal F4: the compact-tool note rides on every system message,
        # even a user-configured prompt, so the model always knows the
        # tool exists (the user-initiated "compact this conversation"
        # path).
        settings = dict(SETTINGS, chatSystemPrompt="Answer in French.")
        chat = self.store.create_chat("Compact note")
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        chat_engine.run_chat_turn(
            store=self.store,
            chat_id=chat["id"],
            user_text="hello",
            settings=settings,
            workspace=self.tmpdir,
            shell=self.shell,
            shell_kind=self.shell_kind,
            command_timeout=30,
            max_output=102400,
            chat_fn=chat_fn,
        )
        system = calls["messages"][0]["content"]
        self.assertIn("compact tool", system)
        self.assertIn(chat_engine.COMPACT_TOOL_NOTE, system)

    def test_new_chat_uses_configured_system_prompt(self):
        # A brand-new chat (no stored messages) must still flow the
        # configured system prompt to the model.
        settings = dict(SETTINGS, chatSystemPrompt="Answer in French.")
        chat = self.store.create_chat("Fresh")
        chat_fn, calls = fake_chat_fn([{"content": "bonjour"}])
        chat_engine.run_chat_turn(
            store=self.store,
            chat_id=chat["id"],
            user_text="hello",
            settings=settings,
            workspace=self.tmpdir,
            shell=self.shell,
            shell_kind=self.shell_kind,
            command_timeout=30,
            max_output=102400,
            chat_fn=chat_fn,
        )
        # The configured prompt leads; the chat context line (goal 5)
        # is appended after it.
        self.assertTrue(calls["messages"][0]["content"].startswith(
            "Answer in French."))
        self.assertIn('Current chat: "Fresh"', calls["messages"][0]["content"])

    def test_chat_system_prompt_helper(self):
        self.assertEqual(
            chat_engine.chat_system_prompt({"chatSystemPrompt": " hi "}), "hi")
        self.assertEqual(
            chat_engine.chat_system_prompt({"chatSystemPrompt": ""}),
            chat_engine.CHAT_SYSTEM_PROMPT)
        self.assertEqual(
            chat_engine.chat_system_prompt({}),
            chat_engine.CHAT_SYSTEM_PROMPT)
        self.assertEqual(
            chat_engine.chat_system_prompt(None),
            chat_engine.CHAT_SYSTEM_PROMPT)

    def test_history_is_sent_to_the_model(self):
        chat_fn, calls = fake_chat_fn([{"content": "first"}, {"content": "second"}])
        self._turn(chat_fn, "one")
        self._turn(chat_fn, "two")
        # The second turn's hydrated history: the first turn's user +
        # assistant messages, then the new user message.
        roles = [m["role"] for m in calls["messages"]]
        self.assertEqual(roles, ["system", "user", "assistant", "user"])
        self.assertEqual(calls["messages"][-1]["content"], "two")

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
            max_output=102400,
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

    def test_board_query_limit_setting_reaches_execute_tool(self):
        # ``query_limit`` must reach execute_tool as the board_query
        # default row cap: seed 5 cards, run a turn with query_limit=2,
        # and assert the tool result reports limit=2 and truncation.
        from ralphman.board import BoardStore
        board_path = os.path.join(self.tmpdir, "ralphman", "data",
                                  "board.db")
        board = BoardStore(board_path=board_path)
        for i in range(5):
            board.create_card("Card %d" % i)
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
        from ralphman.board import BoardStore
        board_path = os.path.join(self.tmpdir, "ralphman", "data",
                                  "board.db")
        board = BoardStore(board_path=board_path)
        for i in range(5):
            board.create_card("Widget %d" % i,
                              description="needle %d" % i)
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

    def test_repeated_identical_calls_warn_block_reflect_and_stop(self):
        # The duplicate ladder: identical calls warn at 2, block at 3, and
        # the turn ends with the explanatory message at the stop threshold.
        stop_at = 5
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call%d" % i,
                "type": "function",
                "function": {"name": "read_file",
                             "arguments": '{"path": "missing.txt"}'},
            }]} for i in range(20)
        ]
        chat_fn, calls = fake_chat_fn(responses)
        events = []
        result = chat_engine.run_chat_turn(
            store=self.store,
            chat_id=self.chat["id"],
            user_text="hello",
            settings=SETTINGS,
            workspace=self.tmpdir,
            shell=self.shell,
            shell_kind=self.shell_kind,
            command_timeout=30,
            max_output=102400,
            chat_fn=chat_fn,
            emit=lambda event_type, payload: events.append((event_type, payload)),
            duplicate_stop_at=stop_at,
        )
        self.assertEqual(result["reply"], chat_engine.STOPPED_DUPLICATE_REPLY)
        # 1 run + 1 warn + 3 blocked = 5 calls, then the turn ends.
        self.assertEqual(calls["count"], stop_at)
        tool_messages = [m for m in self.store.list_messages(self.chat["id"])
                         if m["role"] == "tool"]
        self.assertEqual(len(tool_messages), stop_at)
        self.assertIn("warning: this command and result have now occurred 2",
                      tool_messages[1]["content"])
        self.assertIn("error: duplicate command blocked",
                      tool_messages[2]["content"])
        self.assertNotIn("iteration stopped", tool_messages[-1]["content"])
        event_types = [e[0] for e in events]
        self.assertIn("duplicate_warning", event_types)
        self.assertIn("duplicate_blocked", event_types)
        # The reflection message was injected after the first block.
        user_messages = [m for m in self.store.list_messages(self.chat["id"])
                         if m["role"] == "user"]
        self.assertEqual(len(user_messages), 3)
        self.assertIn("You are repeating yourself", user_messages[1]["content"])

    def test_duplicate_state_resets_between_turns(self):
        # The same command in two separate turns must not be blocked.
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call1",
                "type": "function",
                "function": {"name": "read_file",
                             "arguments": '{"path": "missing.txt"}'},
            }]},
            {"content": "first turn done"},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        self._turn(chat_fn, "one")
        chat_fn2, _ = fake_chat_fn(responses)
        result = self._turn(chat_fn2, "two")
        self.assertEqual(result["reply"], "first turn done")
        tool_messages = [m for m in self.store.list_messages(self.chat["id"])
                         if m["role"] == "tool"]
        self.assertEqual(len(tool_messages), 2)
        for message in tool_messages:
            self.assertNotIn("duplicate command blocked", message["content"])
            self.assertNotIn("warning:", message["content"])

    def test_blocked_call_is_not_executed(self):
        # A blocked call must not touch the filesystem: the write never
        # happens because the ladder blocks it before execution. The first
        # call fails (the file does not exist yet), the second identical
        # call warns, and the third is blocked - the file must never appear.
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call%d" % i,
                "type": "function",
                "function": {"name": "read_file",
                             "arguments": '{"path": "missing.txt"}'},
            }]} for i in range(3)
        ] + [{"content": "ok"}]
        chat_fn, _ = fake_chat_fn(responses)
        self._turn(chat_fn)
        tool_messages = [m for m in self.store.list_messages(self.chat["id"])
                         if m["role"] == "tool"]
        self.assertEqual(len(tool_messages), 3)
        self.assertIn("error: duplicate command blocked",
                      tool_messages[2]["content"])
        # The blocked call did not run: nothing was created.
        self.assertFalse(os.path.exists(os.path.join(self.tmpdir, "missing.txt")))

    def test_tool_call_id_pairing_stays_valid_after_blocks(self):
        # Every blocked call still gets a tool message with its call id, so
        # the stored history keeps valid tool_call_id pairing.
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call%d" % i,
                "type": "function",
                "function": {"name": "read_file",
                             "arguments": '{"path": "missing.txt"}'},
            }]} for i in range(4)
        ] + [{"content": "ok"}]
        chat_fn, calls = fake_chat_fn(responses)
        self._turn(chat_fn)
        messages = self.store.list_messages(self.chat["id"])
        tool_messages = [m for m in messages if m["role"] == "tool"]
        self.assertEqual([m["tool_call_id"] for m in tool_messages],
                         ["call0", "call1", "call2", "call3"])
        # The API messages sent to the model pair every tool call with a
        # tool result.
        sent = calls["messages"]
        assistant_calls = [c for m in sent if m["role"] == "assistant"
                           for c in m["tool_calls"]]
        tool_results = [m for m in sent if m["role"] == "tool"]
        self.assertEqual(sorted(c["id"] for c in assistant_calls),
                         sorted(m["tool_call_id"] for m in tool_results))

    def test_stop_threshold_ends_turn_with_explanatory_message(self):
        # With the default stop threshold (8) the turn ends after 8
        # identical calls even though the model keeps calling.
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call%d" % i,
                "type": "function",
                "function": {"name": "read_file",
                             "arguments": '{"path": "missing.txt"}'},
            }]} for i in range(20)
        ]
        chat_fn, calls = fake_chat_fn(responses)
        result = self._turn(chat_fn)
        self.assertEqual(result["reply"], chat_engine.STOPPED_DUPLICATE_REPLY)
        self.assertEqual(calls["count"], 8)

    def test_model_recovers_after_reflection(self):
        # After a block and reflection the model may recover: distinct
        # calls afterwards run normally and the turn completes.
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call%d" % i,
                "type": "function",
                "function": {"name": "read_file",
                             "arguments": '{"path": "missing.txt"}'},
            }]} for i in range(3)
        ] + [
            {"content": "", "tool_calls": [{
                "id": "call9",
                "type": "function",
                "function": {"name": "read_file",
                             "arguments": '{"path": "other.txt"}'},
            }]},
            {"content": "recovered"},
        ]
        chat_fn, calls = fake_chat_fn(responses)
        result = self._turn(chat_fn)
        self.assertEqual(result["reply"], "recovered")
        self.assertEqual(calls["count"], 5)
        user_messages = [m for m in self.store.list_messages(self.chat["id"])
                         if m["role"] == "user"]
        self.assertEqual(len(user_messages), 2)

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

    def test_empty_model_response_still_stores_assistant_message(self):
        chat_fn, _ = fake_chat_fn([{"content": ""}])
        result = self._turn(chat_fn)
        self.assertEqual(result["reply"], "")
        messages = self.store.list_messages(self.chat["id"])
        self.assertEqual(messages[-1]["role"], "assistant")

    def test_model_and_base_url_come_from_settings(self):
        seen = {}

        def chat_fn(base_url, api_key, model, messages, **kwargs):
            seen["base_url"] = base_url
            seen["model"] = model
            return {"content": "ok"}

        self._turn(chat_fn)
        self.assertEqual(seen["base_url"], "http://127.0.0.1:8080/v1")
        self.assertEqual(seen["model"], "test-model")

    def test_api_call_carries_full_chat_tool_registry(self):
        # Regression test for the original bug: the chat used to call
        # ``ralph.chat``, which hardcoded the core-only loop tool list,
        # so the model never saw the board tools. The engine must pass
        # ``tools=TOOLS`` from ``tools.chat_registry`` (all 28 tools,
        # board, feature, watch, and chat_rename tools included) on
        # every model call.
        from tools.chat_registry import TOOLS
        seen = []

        def chat_fn(base_url, api_key, model, messages, **kwargs):
            seen.append(kwargs.get("tools"))
            return {"content": "ok"}

        self._turn(chat_fn)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0], TOOLS)
        self.assertEqual(len(TOOLS), 30)
        names = [tool["function"]["name"] for tool in TOOLS]
        self.assertIn("goal_list", names)
        self.assertIn("goal_create", names)
        self.assertIn("feature_create", names)
        self.assertIn("feature_watch", names)
        self.assertIn("run_command", names)
        self.assertIn("chat_rename", names)
        self.assertIn("compact", names)

    def test_default_system_prompt_names_no_specific_tools(self):
        # The tool list reaches the model through the API's tools
        # parameter, not the prompt: the default prompt must mention
        # tool *classes* but never specific tool names or counts
        # (enumerating names goes stale as the registry grows). The one
        # exception is ``chat_rename``: goal 5's rename sentence must
        # point the agent at the sanctioned rename path.
        prompt = chat_engine.CHAT_SYSTEM_PROMPT
        for name in ("run_command", "read_file", "write_file", "edit_file",
                     "goal_list", "goal_read", "goal_create",
                     "board_query", "board_search", "feature_create"):
            self.assertNotIn(name, prompt)
        self.assertIn("tools", prompt)
        # The rename sentence names chat_rename and nothing else.
        self.assertIn("chat_rename", prompt)

    def test_system_prompt_points_at_chat_rename(self):
        # Goal 5: the default prompt tells the agent the current chat's
        # title is in the system context and points at chat_rename.
        prompt = chat_engine.CHAT_SYSTEM_PROMPT
        self.assertIn("current chat's title", prompt.lower())
        self.assertIn("chat_rename", prompt)

    def test_system_message_contains_chat_title_and_id(self):
        # Goal 5: every turn's system message carries the current chat's
        # title and id, resolved from the store, so the agent knows its
        # own name without any tool call.
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn)
        system = calls["messages"][0]["content"]
        self.assertIn('Current chat: "Engine"', system)
        self.assertIn("id: %s" % self.chat["id"], system)

    def test_system_message_reflects_rename_from_previous_turn(self):
        # The title is resolved per turn: a rename in an earlier turn
        # shows up in the next turn's system message.
        chat_fn, _ = fake_chat_fn([{"content": "", "tool_calls": [{
            "id": "call1",
            "type": "function",
            "function": {"name": "chat_rename",
                         "arguments": '{"title": "Renamed Chat"}'},
        }]}, {"content": "done"}])
        self._turn(chat_fn)
        chat_fn2, calls2 = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn2, text="second turn")
        system = calls2["messages"][0]["content"]
        self.assertIn('Current chat: "Renamed Chat"', system)

    def test_vanished_chat_omits_context_line_without_crashing(self):
        # Goal 5: when the title lookup fails (chat vanished mid-turn),
        # the injected line is omitted and the turn still runs.
        class VanishingStore:
            def __init__(self, inner):
                self._inner = inner

            def __getattr__(self, name):
                return getattr(self._inner, name)

            def get_chat(self, chat_id):
                raise RuntimeError("chat vanished")

        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        result = chat_engine.run_chat_turn(
            store=VanishingStore(self.store),
            chat_id=self.chat["id"],
            user_text="hello",
            settings=SETTINGS,
            workspace=self.tmpdir,
            shell=self.shell,
            shell_kind=self.shell_kind,
            command_timeout=30,
            max_output=102400,
            chat_fn=chat_fn,
            poll_interval=TEST_POLL_INTERVAL,
        )
        self.assertEqual(result["reply"], "ok")
        system = calls["messages"][0]["content"]
        self.assertNotIn("Current chat:", system)

    def test_chat_rename_tool_renames_the_current_chat(self):
        # The engine wires chat_id + the rename callable into every
        # execute_tool call, so a chat_rename tool call renames the chat
        # the turn is running in (goal 3).
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call1",
                "type": "function",
                "function": {"name": "chat_rename",
                             "arguments": '{"title": "SQLite WAL"}'},
            }]},
            {"content": "done"},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        result = self._turn(chat_fn)
        self.assertEqual(result["reply"], "done")
        self.assertEqual(
            self.store.get_chat(self.chat["id"])["title"], "SQLite WAL")
        messages = self.store.list_messages(self.chat["id"])
        tool_message = [m for m in messages if m["role"] == "tool"][0]
        self.assertIn("SQLite WAL", tool_message["content"])
        self.assertNotIn("error", tool_message["content"])

    # -- Goal F4: the context-pressure nudge -------------------------------

    def _usage(self, prompt_tokens, completion_tokens=10):
        return {"prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens}

    def _seed_older_tool_result(self):
        """Seed a turn whose tool result is older than the keep-recent
        guard, so a later turn has something compactable (the nudge's
        precondition). Mirrors the compact tool's own test seeding."""
        responses = [
            {"content": "", "tool_calls": [
                {"id": "old1", "type": "function",
                 "function": {"name": "read_file",
                              "arguments": '{"path": "missing-old.txt"}'}},
            ]},
            {"content": "seeded"},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        self._turn(chat_fn, text="seed turn")

    def test_nudge_injected_when_percent_at_or_above_threshold(self):
        # Goal F4: turn 1 leaves an older tool result behind; in turn 2
        # the first model call reports 85% of the window, so the second
        # call must see the advisory nudge as a user message (the turn-1
        # result is no longer the most recent group - compactable).
        self._seed_older_tool_result()
        usage = self._usage(108800)  # 85% of 128000
        responses = [
            {"content": "", "tool_calls": [
                {"id": "c1", "type": "function",
                 "function": {"name": "run_command",
                              "arguments": '{"command": "echo hi"}'}},
            ], "usage": usage},
            {"content": "done", "usage": usage},
        ]
        chat_fn, calls = fake_chat_fn(responses)
        self._turn(chat_fn, text="second turn")
        second_call_messages = calls["all_messages"][1]
        nudges = [m for m in second_call_messages
                  if m["role"] == "user"
                  and "compact tool" in (m.get("content") or "")]
        self.assertEqual(len(nudges), 1)
        self.assertIn("85%", nudges[0]["content"])
        # The nudge is also in the transcript so the user sees why.
        stored = [m for m in self.store.list_messages(self.chat["id"])
                  if m["role"] == "user"
                  and "compact tool" in (m.get("content") or "")]
        self.assertEqual(len(stored), 1)

    def test_nudge_not_injected_below_threshold(self):
        # 50% of the window: below the default 80 threshold, no nudge.
        usage = self._usage(64000)
        responses = [
            {"content": "", "tool_calls": [
                {"id": "c1", "type": "function",
                 "function": {"name": "run_command",
                              "arguments": '{"command": "echo hi"}'}},
            ], "usage": usage},
            {"content": "done", "usage": usage},
        ]
        chat_fn, calls = fake_chat_fn(responses)
        self._turn(chat_fn)
        for messages in calls["all_messages"]:
            nudges = [m for m in messages
                      if m["role"] == "user"
                      and "compact tool" in (m.get("content") or "")]
            self.assertEqual(nudges, [])

    def test_nudge_injected_at_most_once_per_turn(self):
        # Every call reports 90%: the nudge fires once, not per call.
        self._seed_older_tool_result()
        usage = self._usage(115200)
        responses = [
            {"content": "", "tool_calls": [
                {"id": "c1", "type": "function",
                 "function": {"name": "run_command",
                              "arguments": '{"command": "echo hi"}'}},
            ], "usage": usage},
            {"content": "", "tool_calls": [
                {"id": "c2", "type": "function",
                 "function": {"name": "run_command",
                              "arguments": '{"command": "echo hi"}'}},
            ], "usage": usage},
            {"content": "done", "usage": usage},
        ]
        chat_fn, calls = fake_chat_fn(responses)
        self._turn(chat_fn, text="second turn")
        stored = [m for m in self.store.list_messages(self.chat["id"])
                  if m["role"] == "user"
                  and "compact tool" in (m.get("content") or "")]
        self.assertEqual(len(stored), 1)

    def test_nudge_skipped_when_nothing_compactable(self):
        # High pressure but no tool results older than the keep-recent
        # guard: the nudge must not fire (nothing to compact).
        usage = self._usage(115200)
        responses = [
            {"content": "", "tool_calls": [
                {"id": "c1", "type": "function",
                 "function": {"name": "run_command",
                              "arguments": '{"command": "echo hi"}'}},
            ], "usage": usage},
            {"content": "done", "usage": usage},
        ]
        chat_fn, calls = fake_chat_fn(responses)
        self._turn(chat_fn)
        # The only tool result is the most recent group: not compactable.
        for messages in calls["all_messages"]:
            nudges = [m for m in messages
                      if m["role"] == "user"
                      and "compact tool" in (m.get("content") or "")]
            self.assertEqual(nudges, [])

    def test_nudge_threshold_setting_is_honoured(self):
        # 50% pressure with compactAtPercent=40: the nudge fires.
        self._seed_older_tool_result()
        usage = self._usage(64000)
        responses = [
            {"content": "", "tool_calls": [
                {"id": "c1", "type": "function",
                 "function": {"name": "run_command",
                              "arguments": '{"command": "echo hi"}'}},
            ], "usage": usage},
            {"content": "done", "usage": usage},
        ]
        chat_fn, calls = fake_chat_fn(responses)
        settings = dict(SETTINGS, compactAtPercent=40)
        self._turn(chat_fn, text="second turn", settings=settings)
        nudges = [m for m in calls["all_messages"][1]
                  if m["role"] == "user"
                  and "compact tool" in (m.get("content") or "")]
        self.assertEqual(len(nudges), 1)
        self.assertIn("50%", nudges[0]["content"])

    def test_meter_recovers_after_compaction(self):
        # Goal F4 item 4: after a mid-turn compaction the next model
        # call's usage (and the context_usage event) reflects the
        # stripped conversation - the percent drops visibly.
        big = self._usage(100000)   # 78% of 128000
        small = self._usage(20000)  # 16% after stripping
        responses1 = [
            {"content": "", "tool_calls": [
                {"id": "call1", "type": "function",
                 "function": {"name": "read_file",
                              "arguments": '{"path": "missing1.txt"}'}},
            ], "usage": big},
            {"content": "noted", "usage": big},
        ]
        chat_fn1, _ = fake_chat_fn(responses1)
        self._turn(chat_fn1, text="first turn")
        responses2 = [
            {"content": "", "tool_calls": [
                {"id": "call3", "type": "function",
                 "function": {"name": "read_file",
                              "arguments": '{"path": "missing3.txt"}'}},
            ], "usage": big},
            {"content": "", "tool_calls": [
                {"id": "callc1", "type": "function",
                 "function": {"name": "compact",
                              "arguments": json.dumps({
                                  "summary": "the file was missing",
                              })}},
            ], "usage": big},
            {"content": "compacted", "usage": small},
        ]
        chat_fn2, _ = fake_chat_fn(responses2)
        events = []
        self._turn(chat_fn2, text="second turn",
                   emit=lambda event_type, payload: events.append(
                       (event_type, payload)))
        percents = [p["percent"] for t, p in events
                    if t == "context_usage"]
        self.assertEqual(percents, [78, 78, 16])
        self.assertLess(percents[-1], percents[0])

    def test_system_prompt_mentions_the_compact_tool(self):
        # Goal F4 item 2: the system message carries the compact-tool
        # note so the model knows the tool exists (user-initiated path).
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn)
        system = calls["messages"][0]["content"]
        self.assertIn("compact tool", system)

    def test_system_prompt_note_rides_on_configured_prompt(self):
        # The note is appended even when chatSystemPrompt is custom.
        settings = dict(SETTINGS, chatSystemPrompt="You are a pirate.")
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn, settings=settings)
        system = calls["messages"][0]["content"]
        self.assertTrue(system.startswith("You are a pirate."))
        self.assertIn("compact tool", system)

    def test_compact_tool_records_compaction_and_echoes_summary(self):
        # Goal F2: the engine wires chat_id + the compact callable into
        # every execute_tool call. A compact tool call on an earlier
        # turn's tool result records the compaction (goal F1's store
        # API) and the tool result message carries the summary; the
        # stored messages are never deleted or modified.
        # Turn 1: two read_file calls produce two tool results.
        responses1 = [
            {"content": "", "tool_calls": [
                {"id": "call1", "type": "function",
                 "function": {"name": "read_file",
                              "arguments": '{"path": "missing.txt"}'}},
                {"id": "call2", "type": "function",
                 "function": {"name": "read_file",
                              "arguments": '{"path": "missing2.txt"}'}},
            ]},
            {"content": "turn one done"},
        ]
        chat_fn1, _ = fake_chat_fn(responses1)
        self._turn(chat_fn1, text="first turn")
        before = self.store.list_messages(self.chat["id"])
        # Turn 2: the model runs one more tool call (so the turn-1
        # results are no longer the most recent group — the keep-recent
        # guard), then compacts both earlier results.
        responses2 = [
            {"content": "", "tool_calls": [{
                "id": "call3",
                "type": "function",
                "function": {"name": "read_file",
                             "arguments": '{"path": "missing3.txt"}'}}]},
            {"content": "", "tool_calls": [{
                "id": "callc1",
                "type": "function",
                "function": {"name": "compact",
                             "arguments": json.dumps({
                                 "summary": "both files were missing",
                             })},
            }]},
            {"content": "compacted"},
        ]
        chat_fn2, _ = fake_chat_fn(responses2)
        result = self._turn(chat_fn2, text="second turn")
        self.assertEqual(result["reply"], "compacted")
        # The compaction is recorded via goal F1's API.
        compactions = self.store.list_compactions(self.chat["id"])
        self.assertEqual(len(compactions), 1)
        self.assertEqual(compactions[0]["tool_call_ids"],
                         ["call1", "call2"])
        self.assertEqual(compactions[0]["summary"],
                         "both files were missing")
        # The tool result message carries the summary; nothing errored.
        messages = self.store.list_messages(self.chat["id"])
        tool_messages = [m for m in messages if m["role"] == "tool"]
        compact_result = [m for m in tool_messages
                          if m["tool_call_id"] == "callc1"][0]
        self.assertIn("both files were missing", compact_result["content"])
        self.assertIn("2 tool result(s)", compact_result["content"])
        self.assertNotIn("error", compact_result["content"])
        # The assistant message carrying the compact call stays intact.
        assistant_with_call = [m for m in messages
                               if m["role"] == "assistant"
                               and any(tc["id"] == "callc1"
                                       for tc in (m.get("tool_calls") or []))]
        self.assertEqual(len(assistant_with_call), 1)
        # Stored messages are never deleted or modified by compaction.
        after = self.store.list_messages(self.chat["id"])
        self.assertEqual(len(after), len(before) + 6)  # user + 3x assistant + 3x tool
        for old, new in zip(before, after[:len(before)]):
            self.assertEqual(old["content"], new["content"])
            self.assertEqual(old["role"], new["role"])

    def test_compact_tool_refuses_when_nothing_compactable(self):
        # Goal C1: with only the most recent tool-result group stored
        # (nothing older than the keep-recent guard), the compact call
        # is refused with an error result; nothing is recorded.
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call1", "type": "function",
                "function": {"name": "read_file",
                             "arguments": '{"path": "missing.txt"}'}}]},
            {"content": "", "tool_calls": [{
                "id": "callc1",
                "type": "function",
                "function": {"name": "compact",
                             "arguments": json.dumps({
                                 "summary": "whatever",
                             })},
            }]},
            {"content": "done"},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        result = self._turn(chat_fn, text="only turn")
        self.assertEqual(result["reply"], "done")
        self.assertEqual(self.store.list_compactions(self.chat["id"]), [])
        messages = self.store.list_messages(self.chat["id"])
        compact_result = [m for m in messages if m["role"] == "tool"
                          and m["tool_call_id"] == "callc1"][0]
        self.assertIn("error", compact_result["content"])
        self.assertIn("nothing to compact", compact_result["content"])

    def test_mid_turn_compaction_strips_the_next_model_call(self):
        # Goal F3: a compact tool call mid-turn takes effect on the
        # *next* model call in the same turn. The fake records every
        # call's message list; the third call must see the stripped
        # conversation (compacted tool result gone, summary anchored in
        # the compact result), and the stored transcript stays whole.
        responses = [
            # Turn 1: one tool result to compact later.
            {"content": "", "tool_calls": [{
                "id": "call1", "type": "function",
                "function": {"name": "read_file",
                             "arguments": '{"path": "missing.txt"}'}}]},
            {"content": "turn one done"},
        ]
        chat_fn1, _ = fake_chat_fn(responses)
        self._turn(chat_fn1, text="first turn")
        before = self.store.list_messages(self.chat["id"])
        # Turn 2: a fresh tool result (so the turn-1 result is no longer
        # the most recent group - the keep-recent guard), then compact
        # the turn-1 result, then reply.
        responses2 = [
            {"content": "", "tool_calls": [{
                "id": "call3", "type": "function",
                "function": {"name": "read_file",
                             "arguments": '{"path": "missing3.txt"}'}}]},
            {"content": "", "tool_calls": [{
                "id": "callc1", "type": "function",
                "function": {"name": "compact",
                             "arguments": json.dumps({
                                 "summary": "the file was missing",
                             })}}]},
            {"content": "compacted"},
        ]
        seen = []

        def recording_chat_fn(base_url, api_key, model, messages, **kwargs):
            # Deep copy: the engine may rebuild the list in place.
            import copy
            seen.append(copy.deepcopy(messages))
            return responses2[min(len(seen) - 1, len(responses2) - 1)]

        result = self._turn(recording_chat_fn, text="second turn")
        self.assertEqual(result["reply"], "compacted")
        self.assertEqual(len(seen), 3)
        # Call 1 (before the compaction): the turn-1 result is present.
        first_tool_ids = [m.get("tool_call_id") for m in seen[0]
                          if m["role"] == "tool"]
        self.assertIn("call1", first_tool_ids)
        # Call 2 (after the read_file, before the compact): still there.
        second_tool_ids = [m.get("tool_call_id") for m in seen[1]
                           if m["role"] == "tool"]
        self.assertIn("call1", second_tool_ids)
        # Call 3 (after the compact): the compacted result is stripped
        # from the API view - no orphan tool message, no orphan call.
        third = seen[2]
        third_tool_ids = [m.get("tool_call_id") for m in third
                          if m["role"] == "tool"]
        self.assertNotIn("call1", third_tool_ids)
        # Group consistency: every tool message has a matching call in
        # the preceding assistant message, and vice versa.
        call_ids = set()
        for message in third:
            if message["role"] == "assistant":
                for call in message.get("tool_calls") or []:
                    call_ids.add(call["id"])
        for message in third:
            if message["role"] == "tool":
                self.assertIn(message["tool_call_id"], call_ids)
        # The summary is anchored in the compact tool's own result: the
        # compact call's assistant message keeps its tool_calls entry
        # (rule 4 - the compact result is never stripped).
        compact_assistants = [m for m in third
                              if m["role"] == "assistant"
                              and any(c["id"] == "callc1"
                                      for c in m.get("tool_calls") or [])]
        self.assertEqual(len(compact_assistants), 1)
        # The compact result itself is not in the API list yet: it was
        # appended to the in-memory list *before* the rebuild, and the
        # rebuild reads the store (the result is persisted after the
        # loop). It reaches the model on the next turn's build.
        compact_results = [m for m in third if m["role"] == "tool"
                           and m.get("tool_call_id") == "callc1"]
        self.assertEqual(len(compact_results), 0)
        # The next turn sees the summary anchored in the compact result.
        chat_fn3, calls3 = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn3, text="third turn")
        third_turn_tools = [m for m in calls3["messages"]
                            if m["role"] == "tool"]
        self.assertNotIn("call1", [m.get("tool_call_id")
                                   for m in third_turn_tools])
        anchored = [m for m in third_turn_tools
                    if m.get("tool_call_id") == "callc1"]
        self.assertEqual(len(anchored), 1)
        self.assertIn("the file was missing", anchored[0]["content"])
        # The stored transcript is unchanged: every message from before
        # the turn is still there, byte-identical, plus the new ones
        # (user + 3x assistant + 4x tool: call3, callc1, and the third
        # turn's user + assistant).
        after = self.store.list_messages(self.chat["id"])
        self.assertEqual(len(after), len(before) + 8)
        for old, new in zip(before, after[:len(before)]):
            self.assertEqual(old["content"], new["content"])
            self.assertEqual(old["role"], new["role"])
            self.assertEqual(old.get("tool_call_id"),
                             new.get("tool_call_id"))

    def test_api_key_defaults_to_environment(self):
        os.environ["RALPH_API_KEY"] = "env-key"
        try:
            seen = {}

            def chat_fn(base_url, api_key, model, messages, **kwargs):
                seen["api_key"] = api_key
                return {"content": "ok"}

            self._turn(chat_fn)
            self.assertEqual(seen["api_key"], "env-key")
        finally:
            del os.environ["RALPH_API_KEY"]


class BuildChatMessagesCompactionTest(unittest.TestCase):
    """Goal F1/F3: the builder strips compacted tool results.

    Goal F1 added the identification (``compactions`` in, flag off);
    goal F3 flipped the wiring: stripping is on by default, the
    compacted tool messages are dropped from the API view, and the
    assistant ``tool_calls`` arrays are edited to stay group-consistent.
    """

    HISTORY = [
        {"role": "user", "content": "do the thing"},
        {"role": "assistant", "content": "",
         "tool_calls": [{"id": "call_1", "type": "function",
                         "function": {"name": "run", "arguments": "{}"}}]},
        {"role": "tool", "content": "result one", "tool_call_id": "call_1"},
        {"role": "assistant", "content": "done"},
    ]

    COMPACTIONS = [{"id": 1, "tool_call_ids": ["call_1"],
                    "summary": "ran the thing", "created": 1.0}]

    def _baseline(self, history=None):
        # The unstripped view: no compactions at all.
        return chat_engine.build_chat_messages(
            history if history is not None else self.HISTORY)

    def test_stripping_flag_off_keeps_everything(self):
        # The opt-out path (flag explicitly off) is unchanged: the
        # compactions are identified but nothing is stripped.
        built = chat_engine.build_chat_messages(
            self.HISTORY, compactions=self.COMPACTIONS,
            strip_compacted=False)
        self.assertEqual(built, self._baseline(self.HISTORY))

    def test_no_compactions_matches_baseline(self):
        self.assertEqual(chat_engine.build_chat_messages(self.HISTORY),
                         self._baseline())
        self.assertEqual(
            chat_engine.build_chat_messages(self.HISTORY, compactions=[]),
            self._baseline())

    def test_stripping_drops_compacted_tool_messages_and_call(self):
        built = chat_engine.build_chat_messages(
            self.HISTORY, compactions=self.COMPACTIONS, strip_compacted=True)
        baseline = self._baseline()
        # The compacted tool message is gone; the assistant message's
        # tool_calls array emptied and its content was empty, so the
        # whole message is omitted (group atomicity, rule 2).
        self.assertEqual(len(built), len(baseline) - 2)
        self.assertNotIn("tool", [m["role"] for m in built])
        self.assertEqual(
            built,
            [{"role": "system", "content": baseline[0]["content"]},
             {"role": "user", "content": "do the thing"},
             {"role": "assistant", "content": "done"}])

    def test_stripping_flag_without_compactions_is_unchanged(self):
        built = chat_engine.build_chat_messages(
            self.HISTORY, strip_compacted=True)
        self.assertEqual(built, self._baseline())

    def test_partially_stripped_array_edits_down_to_survivors(self):
        # Defensive path (goal C2): all-or-nothing compaction never
        # records a partial group, but if a recorded compaction covers
        # only some of an assistant message's calls, the array is
        # edited down to the survivor and the message stays (its
        # content is preserved) - group consistency is never broken.
        history = [
            {"role": "user", "content": "two things"},
            {"role": "assistant", "content": "checking",
             "tool_calls": [
                 {"id": "call_1", "type": "function",
                  "function": {"name": "run", "arguments": "{}"}},
                 {"id": "call_2", "type": "function",
                  "function": {"name": "run", "arguments": "{}"}},
             ]},
            {"role": "tool", "content": "result one",
             "tool_call_id": "call_1"},
            {"role": "tool", "content": "result two",
             "tool_call_id": "call_2"},
            {"role": "assistant", "content": "done"},
        ]
        compactions = [{"id": 1, "tool_call_ids": ["call_1"],
                        "summary": "ran one", "created": 1.0}]
        built = chat_engine.build_chat_messages(
            history, compactions=compactions, strip_compacted=True)
        # The compacted tool message is gone; the survivor stays.
        tool_ids = [m.get("tool_call_id") for m in built
                    if m["role"] == "tool"]
        self.assertEqual(tool_ids, ["call_2"])
        # The assistant message stays with its content and the edited
        # array (group atomicity: no orphan tool message).
        assistant = [m for m in built if m["role"] == "assistant"
                     and m.get("tool_calls")][0]
        self.assertEqual(assistant["content"], "checking")
        self.assertEqual([c["id"] for c in assistant["tool_calls"]],
                         ["call_2"])

    def test_all_stripped_with_content_keeps_plain_assistant_message(self):
        # Rule 2, content branch: every call's result was stripped but
        # the assistant message carries prose. The array is dropped and
        # the message stays as a plain content message.
        history = [
            {"role": "user", "content": "do the thing"},
            {"role": "assistant", "content": "let me check",
             "tool_calls": [{"id": "call_1", "type": "function",
                             "function": {"name": "run",
                                          "arguments": "{}"}}]},
            {"role": "tool", "content": "result one",
             "tool_call_id": "call_1"},
            {"role": "assistant", "content": "done"},
        ]
        built = chat_engine.build_chat_messages(
            history, compactions=self.COMPACTIONS, strip_compacted=True)
        self.assertNotIn("tool", [m["role"] for m in built])
        assistants = [m for m in built if m["role"] == "assistant"]
        self.assertEqual(len(assistants), 2)
        self.assertEqual(assistants[0]["content"], "let me check")
        self.assertNotIn("tool_calls", assistants[0])
        self.assertEqual(assistants[1]["content"], "done")

    def test_two_accumulated_compactions_both_apply(self):
        # Compactions accumulate (goal C2: in practice one all-or-nothing
        # compaction covers everything eligible, but the builder still
        # applies every recorded compaction); each recorded compaction
        # applies to the API view.
        history = [
            {"role": "user", "content": "three things"},
            {"role": "assistant", "content": "",
             "tool_calls": [{"id": "call_1", "type": "function",
                             "function": {"name": "run",
                                          "arguments": "{}"}}]},
            {"role": "tool", "content": "result one",
             "tool_call_id": "call_1"},
            {"role": "assistant", "content": "",
             "tool_calls": [{"id": "call_2", "type": "function",
                             "function": {"name": "run",
                                          "arguments": "{}"}}]},
            {"role": "tool", "content": "result two",
             "tool_call_id": "call_2"},
            {"role": "assistant", "content": "done"},
        ]
        compactions = [
            {"id": 1, "tool_call_ids": ["call_1"],
             "summary": "first", "created": 1.0},
            {"id": 2, "tool_call_ids": ["call_2"],
             "summary": "second", "created": 2.0},
        ]
        built = chat_engine.build_chat_messages(
            history, compactions=compactions, strip_compacted=True)
        # Both compacted tool results and both emptied assistant
        # messages are gone; only system, user and the final reply stay.
        self.assertEqual(
            built,
            [{"role": "system", "content": built[0]["content"]},
             {"role": "user", "content": "three things"},
             {"role": "assistant", "content": "done"}])

    def test_all_or_nothing_compaction_strips_everything_but_recent_group(self):
        # Goal C2: one compaction recording every eligible id strips
        # all those tool messages and their (empty-content) assistant
        # messages; the most recent group survives with its assistant
        # message intact - no orphan entries anywhere.
        history = [
            {"role": "user", "content": "three things"},
            {"role": "assistant", "content": "",
             "tool_calls": [{"id": "call_1", "type": "function",
                             "function": {"name": "run",
                                          "arguments": "{}"}}]},
            {"role": "tool", "content": "result one",
             "tool_call_id": "call_1"},
            {"role": "assistant", "content": "",
             "tool_calls": [{"id": "call_2", "type": "function",
                             "function": {"name": "run",
                                          "arguments": "{}"}}]},
            {"role": "tool", "content": "result two",
             "tool_call_id": "call_2"},
            {"role": "assistant", "content": "",
             "tool_calls": [{"id": "call_3", "type": "function",
                             "function": {"name": "run",
                                          "arguments": "{}"}}]},
            {"role": "tool", "content": "result three",
             "tool_call_id": "call_3"},
            {"role": "assistant", "content": "done"},
        ]
        # The compact tool records every eligible id at once (goal C1):
        # everything except the most recent group (call_3).
        compactions = [{"id": 1,
                        "tool_call_ids": ["call_1", "call_2"],
                        "summary": "ran two things",
                        "created": 1.0}]
        built = chat_engine.build_chat_messages(
            history, compactions=compactions, strip_compacted=True)
        # Both compacted tool results and both emptied assistant
        # messages are gone; the most recent group survives intact.
        self.assertEqual(
            built,
            [{"role": "system", "content": built[0]["content"]},
             {"role": "user", "content": "three things"},
             {"role": "assistant", "content": "",
              "tool_calls": [{"id": "call_3", "type": "function",
                              "function": {"name": "run",
                                           "arguments": "{}"}}]},
             {"role": "tool", "content": "result three",
              "tool_call_id": "call_3"},
             {"role": "assistant", "content": "done"}])
        # The surviving assistant message's tool_calls array is intact:
        # no orphan entries, no edited-down array.
        survivor = [m for m in built if m["role"] == "assistant"
                    and m.get("tool_calls")][0]
        self.assertEqual(survivor["tool_calls"],
                         history[5]["tool_calls"])

    def test_stripped_tool_call_ids_helper(self):
        self.assertEqual(
            chat_engine.stripped_tool_call_ids(self.COMPACTIONS),
            {"call_1"})
        self.assertEqual(chat_engine.stripped_tool_call_ids(None), set())
        self.assertEqual(chat_engine.stripped_tool_call_ids([]), set())
        self.assertEqual(
            chat_engine.stripped_tool_call_ids(
                [{"tool_call_ids": ["a", "b"]},
                 {"tool_call_ids": ["b", "c"]}]),
            {"a", "b", "c"})


if __name__ == "__main__":
    unittest.main()
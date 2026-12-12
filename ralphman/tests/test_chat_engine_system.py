#!/usr/bin/env python3
"""System-message and chat-context tests for the chat engine
(ralphman/chat_engine.py): prompt content rules (goal 5), the chat
title/id context line, rename reflection, and the chat_rename tool
wiring (goal 3).

Split out of the former ``test_chat_engine.py`` (goal: split by area).
Shared fixtures live in ``chat_engine_helpers.py``.

Run with:  python -m unittest ralphman.tests.test_chat_engine_system -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import chat_engine  # noqa: E402
from chat_engine_helpers import (  # noqa: E402
    SETTINGS,
    TEST_POLL_INTERVAL,
    ChatEngineTestCase,
    fake_chat_fn,
)


class ChatEngineSystemMessageTest(ChatEngineTestCase):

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


if __name__ == "__main__":
    unittest.main()
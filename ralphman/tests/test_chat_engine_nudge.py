#!/usr/bin/env python3
"""The chat system message carries the tool-precedence nudge.

``build_chat_messages`` appends the nudge generated from the chat
registry's tool names after ``COMPACT_TOOL_NOTE`` (same append
pattern), so it rides on every system message even when
``chatSystemPrompt`` is user-configured. ``run_chat_turn`` passes the
chat registry's names on every turn.

Run with:  python -m unittest ralphman.tests.test_chat_engine_nudge -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import chat_engine  # noqa: E402
from chat_engine_helpers import (  # noqa: E402
    SETTINGS,
    ChatEngineTestCase,
    fake_chat_fn,
)
from tools.chat_registry import TOOLS as CHAT_TOOL_SPECS  # noqa: E402
from tools.code.descriptions import supported_languages_text  # noqa: E402
from tools.nudge import tool_precedence_nudge  # noqa: E402

#: The chat registry's tool names, read from its specs at runtime.
CHAT_TOOL_NAMES = [spec["function"]["name"] for spec in CHAT_TOOL_SPECS]


class BuildChatMessagesNudgeTest(unittest.TestCase):
    def test_nudge_appended_after_compact_note(self):
        built = chat_engine.build_chat_messages(
            [], tool_names=CHAT_TOOL_NAMES)
        system = built[0]["content"]
        self.assertIn("Tool precedence", system)
        note_at = system.index(chat_engine.COMPACT_TOOL_NOTE)
        nudge_at = system.index("Tool precedence")
        self.assertLess(note_at, nudge_at)

    def test_nudge_survives_a_user_configured_prompt(self):
        settings = dict(SETTINGS, chatSystemPrompt="You are a pirate.")
        built = chat_engine.build_chat_messages([], settings=settings,
                                                tool_names=CHAT_TOOL_NAMES)
        system = built[0]["content"]
        self.assertTrue(system.startswith("You are a pirate."))
        self.assertIn("Tool precedence", system)

    def test_no_tool_names_means_no_nudge(self):
        # The classifier's trimmed-history path passes no tool names.
        built = chat_engine.build_chat_messages([])
        self.assertNotIn("Tool precedence", built[0]["content"])


class ChatTurnNudgeTest(ChatEngineTestCase):
    def test_turn_system_message_carries_the_nudge(self):
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn)
        system = calls["messages"][0]["content"]
        self.assertIn("Tool precedence", system)
        # The block matches the chat registry's actual specs.
        expected = tool_precedence_nudge(
            CHAT_TOOL_NAMES, supported_languages_text())
        self.assertIn(expected, system)


if __name__ == "__main__":
    unittest.main()
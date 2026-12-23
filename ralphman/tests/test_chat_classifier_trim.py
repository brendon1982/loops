#!/usr/bin/env python3
"""History-trim tests for ``chat_classifier.build_classify_messages``.

The classifier runs a one-shot model call on a trimmed view of the
stored history (tools=[], bounded input). These tests pin the trim
rules:

* ``role == "tool"`` messages never survive the trim — carrying a
  tool message through without its matching assistant ``tool_calls``
  entry would produce an orphan the shared well-formedness validator
  (and strict OpenAI-compatible endpoints) reject. This was caught
  live by the api_router chokepoint warning on a production chat.
* Assistant messages whose trimmed content is empty are dropped —
  without tool_calls they carry no title signal.
* The message cap counts the surviving (trimmed) list; per-message
  content capping still applies; the classifier instruction stays the
  final user message.

``build_classify_messages`` is pure (no store, no model, no clock),
so these tests need no paths/template harness — only the module
imports and the per-module network guard.

Run with:  python -m unittest ralphman.tests.test_chat_classifier_trim -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

# Per-module guard (network), installed below.
from shared import network_guard  # noqa: E402


def setUpModule():
    """Install the per-module network guard."""
    network_guard.setUpModule()


def tearDownModule():
    """Uninstall the per-module network guard."""
    network_guard.tearDownModule()


import chat_classifier  # noqa: E402


class ClassifyRecipeMetadataTest(unittest.TestCase):
    """``CLASSIFY_RECIPE`` matches what ``build_classify_messages``
    actually produces: the system portion is the chat recipe (not a
    duplicate), and the declared trailing user message is the exact
    final message the builder appends."""

    def test_trailing_user_section_matches_the_appended_message(self):
        messages = chat_classifier.build_classify_messages([
            {"role": "user", "content": "hello there"},
        ])
        declared = chat_classifier.CLASSIFY_RECIPE[
            "trailing_user_messages"][0]
        self.assertEqual(declared["role"], messages[-1]["role"])
        self.assertEqual(declared["text"], messages[-1]["content"])
        # The declared text is the same constant the builder appends.
        self.assertEqual(declared["text"], chat_classifier.CLASSIFY_PROMPT)

    def test_system_portion_references_the_chat_recipe(self):
        # The classifier reuses the chat system-prompt recipe; the
        # metadata must reference it, not restate its sections.
        declared = chat_classifier.CLASSIFY_RECIPE["system"]
        self.assertEqual(
            declared["recipe"],
            "ralphman.chat_engine.system_prompt.compose_system_prompt")

    def test_build_appends_exactly_one_trailing_user_message(self):
        messages = chat_classifier.build_classify_messages([
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi"},
        ])
        trailing = chat_classifier.CLASSIFY_RECIPE[
            "trailing_user_messages"]
        self.assertEqual(len(trailing), 1)
        # The declared single trailing message is the final message.
        self.assertEqual(messages[-1]["role"], "user")
        self.assertEqual(messages[-1]["content"],
                         trailing[0]["text"])


class BuildClassifyMessagesTrimTest(unittest.TestCase):
    def test_trim_drops_tool_messages_and_is_wellformed(self):
        """Reproduction for the production well-formedness warning: a
        stored history with a tool-call turn shaped like the live
        capture (user / empty assistant / tool with id / assistant /
        user) must trim to a list with NO orphan tool messages and no
        empty-content assistant messages, and must pass the shared
        well-formedness validator."""
        from shared.message_wellformedness import validate_messages
        history = [
            {"role": "user", "content": "List the files here"},
            {"role": "assistant", "content": None,
             "tool_calls": [{"id": "call_1", "type": "function",
                             "function": {"name": "bash",
                                          "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "call_1",
             "content": "file1.py\nfile2.py"},
            {"role": "assistant", "content": "The folder has two files."},
            {"role": "user", "content": "Thanks"},
        ]
        messages = chat_classifier.build_classify_messages(history)
        # No tool role survives the trim (the classifier runs with
        # tools=[]; raw tool output is not a title signal).
        self.assertNotIn("tool", [m["role"] for m in messages])
        # No empty-content assistant message (malformed-adjacent: no
        # content and no tool_calls after the trim).
        for message in messages:
            if message["role"] == "assistant":
                self.assertTrue(message["content"])
        # The shared chokepoint validator's verdict: well-formed.
        self.assertEqual(validate_messages(messages), [])

    def test_trim_of_tool_only_history_has_no_orphans(self):
        """A history whose messages after the first user message are
        only tool calls and tool results trims to just the user
        message: no orphan tool message, no empty assistant."""
        from shared.message_wellformedness import validate_messages
        history = [
            {"role": "user", "content": "Do the thing"},
            {"role": "assistant", "content": "",
             "tool_calls": [{"id": "call_1", "type": "function",
                             "function": {"name": "bash",
                                          "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "call_1", "content": "done"},
            {"role": "assistant", "content": None, "tool_calls": []},
        ]
        messages = chat_classifier.build_classify_messages(history)
        trimmed = [m for m in messages if m["role"] != "system"]
        self.assertEqual(trimmed, [
            {"role": "user", "content": "Do the thing"},
            {"role": "user", "content": chat_classifier.CLASSIFY_PROMPT},
        ])
        self.assertEqual(validate_messages(messages), [])

    def test_trim_keeps_prompt_last_and_caps_content(self):
        """The classifier instruction stays the final user message and
        the per-message content cap still applies to the trimmed list."""
        history = [
            {"role": "user", "content": "x" * 5000},
            {"role": "assistant", "content": "y" * 3000},
        ]
        messages = chat_classifier.build_classify_messages(history)
        self.assertEqual(messages[-1],
                         {"role": "user",
                          "content": chat_classifier.CLASSIFY_PROMPT})
        for message in messages:
            self.assertLessEqual(
                len(message["content"]),
                chat_classifier.MAX_CLASSIFY_CONTENT_CHARS)
        # The cap bites: both contents were trimmed to the cap.
        trimmed = [m for m in messages if m["role"] != "system"]
        self.assertEqual(len(trimmed[0]["content"]),
                         chat_classifier.MAX_CLASSIFY_CONTENT_CHARS)
        self.assertEqual(len(trimmed[1]["content"]),
                         chat_classifier.MAX_CLASSIFY_CONTENT_CHARS)


if __name__ == "__main__":
    unittest.main()

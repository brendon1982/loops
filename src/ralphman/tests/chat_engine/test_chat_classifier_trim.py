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

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_classifier_trim -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", ".."))

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))

# Per-module guards (network + client tripwire), installed below. The
# tripwire is the invariant "nothing in a service-layer test reaches a
# real model call": the classifier runs against the ``_test_chat_fn``
# seam, so a seam miss must fail loudly instead of issuing an HTTP call
# to a real inference engine.
from ralphman.shared import client_tripwire, network_guard  # noqa: E402


def setUpModule():
    """Install the per-module guards (see the comment above the import)."""
    network_guard.setUpModule()
    client_tripwire.setUpModule()


def tearDownModule():
    """Uninstall the per-module guards."""
    client_tripwire.tearDownModule()
    network_guard.tearDownModule()


from ralphman.chat_support import chat_classifier  # noqa: E402

class BuildClassifyMessagesTrimTest(unittest.TestCase):
    def test_trim_drops_tool_messages_and_is_wellformed(self):
        """Reproduction for the production well-formedness warning: a
        stored history with a tool-call turn shaped like the live
        capture (user / empty assistant / tool with id / assistant /
        user) must trim to a list with NO orphan tool messages and no
        empty-content assistant messages, and must pass the shared
        well-formedness validator."""
        from ralphman.shared.message_wellformedness import validate_messages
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
        from ralphman.shared.message_wellformedness import validate_messages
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

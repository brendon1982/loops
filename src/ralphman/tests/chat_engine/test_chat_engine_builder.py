#!/usr/bin/env python3
"""Builder tests for the chat engine (ralphman/chat_engine.py):
``build_chat_messages``' compaction-stripping rules (goals F1/F3/C2)
and the ``stripped_tool_call_ids`` helper.

Split out of the former ``test_chat_engine.py`` (goal: split by area).

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_engine_builder -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))

# Per-module guards (network + chat-store flush), installed below.
from ralphman.shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import ralphman.chat_engine  # noqa: E402
chat_engine = ralphman.chat_engine  # noqa: F811


class BuildChatMessagesCompactionTest(unittest.TestCase):
    """The builder strips compacted tool results.

    The identification (``compactions`` in, flag off) came first; the
    wiring was later flipped: stripping is on by default, the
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
        # Defensive path: all-or-nothing compaction never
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
        # Compactions accumulate (in practice one all-or-nothing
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

    def test_all_or_nothing_compaction_strips_everything(self):
        # One compaction recording every eligible id strips
        # all those tool messages and their (empty-content) assistant
        # messages - no orphan entries anywhere. The keep-recent guard
        # is gone: the most recent group is compactable too.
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
        # The compact tool records every eligible id at once:
        # everything, including the most recent group.
        compactions = [{"id": 1,
                        "tool_call_ids": ["call_1", "call_2", "call_3"],
                        "summary": "ran three things",
                        "created": 1.0}]
        built = chat_engine.build_chat_messages(
            history, compactions=compactions, strip_compacted=True)
        # Every compacted tool result and every emptied assistant
        # message is gone.
        self.assertEqual(
            built,
            [{"role": "system", "content": built[0]["content"]},
             {"role": "user", "content": "three things"},
             {"role": "assistant", "content": "done"}])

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

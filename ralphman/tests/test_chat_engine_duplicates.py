#!/usr/bin/env python3
"""Duplicate-call ladder tests for the chat engine
(ralphman/chat_engine.py): the warn/block/reflect/stop ladder for
repeated identical tool calls, per-turn state reset, and tool_call_id
pairing after blocks.

Split out of the former ``test_chat_engine.py`` (goal: split by area).
Shared fixtures live in ``chat_engine_helpers.py``.

Run with:  python -m unittest ralphman.tests.test_chat_engine_duplicates -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Per-module guards (network + chat-store flush), installed below.
from shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import chat_engine  # noqa: E402
from chat_engine_helpers import (  # noqa: E402
    SETTINGS,
    ChatEngineTestCase,
    fake_chat_fn,
)


class ChatEngineDuplicateLadderTest(ChatEngineTestCase):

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
        self.assertIn("You seem to be stuck in a loop", user_messages[1]["content"])

    def test_reflection_names_better_action_for_blocked_read(self):
        # A blocked read intent on a file produces a reflection that
        # names the concrete better action (read_file with the target
        # path, code_outline / code_symbol_at) instead of only asking
        # for "a genuinely different action".
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call%d" % i,
                "type": "function",
                "function": {"name": "read_file",
                             "arguments": '{"path": "notes.md", '
                                          '"start_line": 10, '
                                          '"end_line": 20}'},
            }]} for i in range(3)
        ] + [{"content": "ok"}]
        chat_fn, _ = fake_chat_fn(responses)
        self._turn(chat_fn)
        user_messages = [m for m in self.store.list_messages(self.chat["id"])
                         if m["role"] == "user"]
        reflection = user_messages[1]["content"]
        self.assertIn("You seem to be stuck in a loop", reflection)
        self.assertIn("read_file", reflection)
        self.assertIn("notes.md", reflection)
        self.assertIn("code_outline", reflection)
        self.assertIn("code_symbol_at", reflection)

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

    def test_disabled_kill_switch_suppresses_ladder_entirely(self):
        # With duplicate_detection_enabled=False the ladder never trips:
        # repeated identical calls run every time, producing no warning,
        # no block, no reflection message, no stop reply, and no
        # duplicate events; the turn runs to its normal end.
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call%d" % i,
                "type": "function",
                "function": {"name": "read_file",
                             "arguments": '{"path": "missing.txt"}'},
            }]} for i in range(4)
        ] + [{"content": "done"}]
        chat_fn, calls = fake_chat_fn(responses)
        events = []
        result = self._turn(
            chat_fn,
            duplicate_detection_enabled=False,
            emit=lambda event_type, payload: events.append((event_type,
                                                            payload)),
        )
        self.assertEqual(result["reply"], "done")
        self.assertEqual(calls["count"], 5)
        tool_messages = [m for m in self.store.list_messages(self.chat["id"])
                         if m["role"] == "tool"]
        self.assertEqual(len(tool_messages), 4)
        for message in tool_messages:
            self.assertNotIn("warning:", message["content"])
            self.assertNotIn("error: duplicate command blocked",
                             message["content"])
        event_types = [e[0] for e in events]
        self.assertNotIn("duplicate_warning", event_types)
        self.assertNotIn("duplicate_blocked", event_types)
        # No reflection message was injected: only the one user message.
        user_messages = [m for m in self.store.list_messages(self.chat["id"])
                         if m["role"] == "user"]
        self.assertEqual(len(user_messages), 1)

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


if __name__ == "__main__":
    unittest.main()

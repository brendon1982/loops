#!/usr/bin/env python3
"""Compaction tests for the chat engine (ralphman/chat_engine.py): the
context-pressure nudge, the compact tool wiring, mid-turn
compaction, and the ``compaction_recorded`` event.

Split out of the former ``test_chat_engine.py`` (split by area).
Shared fixtures live in ``chat_engine_helpers.py``.
"""

import json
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


class ChatEngineCompactionTest(ChatEngineTestCase):

    # -- The context-pressure nudge ----------------------------------------

    def _usage(self, prompt_tokens, completion_tokens=10):
        return {"prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens}

    def _seed_older_tool_result(self):
        """Seed a turn that leaves a tool result behind, so a later turn
        has something compactable (the nudge's precondition). Mirrors
        the compact tool's own test seeding."""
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
        # Turn 1 leaves a tool result behind; in turn 2 the
        # first model call reports 85% of the window, so the second call
        # must see the advisory nudge as a user message (the turn-1
        # result is compactable).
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
        # High pressure but zero tool results stored: the nudge must not
        # fire (nothing to compact).
        usage = self._usage(115200)
        responses = [
            {"content": "done", "usage": usage},
        ]
        chat_fn, calls = fake_chat_fn(responses)
        self._turn(chat_fn)
        # No tool results at all: nothing is compactable.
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
        # After a mid-turn compaction the next model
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

    def test_compact_tool_records_compaction_without_echoing_summary(self):
        # A compact tool call on an earlier turn's tool result records
        # the compaction (via the store API); the result
        # carries only confirmation metadata (the summary survives in
        # the tool-call arguments); stored messages are never modified.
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
        # Turn 2: the model compacts both earlier results (a compact may
        # run at any point — the old keep-recent guard is gone).
        responses2 = [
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
        # The compaction is recorded via the store API.
        compactions = self.store.list_compactions(self.chat["id"])
        self.assertEqual(len(compactions), 1)
        self.assertEqual(compactions[0]["tool_call_ids"],
                         ["call1", "call2"])
        self.assertEqual(compactions[0]["summary"],
                         "both files were missing")
        # The result carries confirmation metadata, not the summary.
        messages = self.store.list_messages(self.chat["id"])
        compact_result = [m for m in messages if m["role"] == "tool"
                          and m["tool_call_id"] == "callc1"][0]
        self.assertIn("2 tool result(s)", compact_result["content"])
        self.assertIn("saved", compact_result["content"])
        self.assertNotIn("both files were missing",
                         compact_result["content"])
        self.assertNotIn("error", compact_result["content"])
        # The assistant message carrying the compact call stays intact.
        assistant_with_call = [m for m in messages
                               if m["role"] == "assistant"
                               and any(tc["id"] == "callc1"
                                       for tc in (m.get("tool_calls") or []))]
        self.assertEqual(len(assistant_with_call), 1)
        # Stored messages are never deleted or modified by compaction.
        after = self.store.list_messages(self.chat["id"])
        self.assertEqual(len(after), len(before) + 4)  # user + 2x assistant + 2x tool
        for old, new in zip(before, after[:len(before)], strict=False):
            self.assertEqual(old["content"], new["content"])
            self.assertEqual(old["role"], new["role"])

    def test_compact_tool_refuses_when_nothing_compactable(self):
        # With zero tool results stored, the compact call is
        # refused with an error result; nothing is recorded.
        responses = [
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

    def test_compact_tool_compacts_the_current_turns_results(self):
        # The old keep-recent guard is gone: a compact may run at any
        # point, including on the very tool results of the current turn.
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
                                 "summary": "the file was missing",
                             })},
            }]},
            {"content": "done"},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        result = self._turn(chat_fn, text="only turn")
        self.assertEqual(result["reply"], "done")
        compactions = self.store.list_compactions(self.chat["id"])
        self.assertEqual(len(compactions), 1)
        self.assertEqual(compactions[0]["tool_call_ids"], ["call1"])
        messages = self.store.list_messages(self.chat["id"])
        compact_result = [m for m in messages if m["role"] == "tool"
                          and m["tool_call_id"] == "callc1"][0]
        self.assertNotIn("error", compact_result["content"])
        self.assertIn("1 tool result(s)", compact_result["content"])
        self.assertNotIn("the file was missing", compact_result["content"])

    def test_mid_turn_compaction_strips_the_next_model_call(self):
        # A compact tool call mid-turn takes effect on the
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
        # Turn 2: compact the turn-1 result, then reply.
        responses2 = [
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
        self.assertEqual(len(seen), 2)
        # Call 1 (before the compaction): the turn-1 result is present.
        first_tool_ids = [m.get("tool_call_id") for m in seen[0]
                          if m["role"] == "tool"]
        self.assertIn("call1", first_tool_ids)
        # Call 2 (after the compact): the compacted result is stripped
        # from the API view - no orphan tool message, no orphan call.
        third = seen[1]
        third_tool_ids = [m.get("tool_call_id") for m in third
                          if m["role"] == "tool"]
        self.assertNotIn("call1", third_tool_ids)
        # The compact call's assistant message keeps its tool_calls
        # entry (rule 4 - the compact result is never stripped).
        compact_assistants = [m for m in third
                              if m["role"] == "assistant"
                              and any(c["id"] == "callc1"
                                      for c in m.get("tool_calls") or [])]
        self.assertEqual(len(compact_assistants), 1)
        # The compact result IS in the API view already: the rebuild
        # runs after the result is persisted, so the compact call's
        # tool_calls entry is never orphaned mid-turn.
        compact_results = [m for m in third if m["role"] == "tool"
                           and m.get("tool_call_id") == "callc1"]
        self.assertEqual(len(compact_results), 1)
        self.assertIn("tool result(s)", compact_results[0]["content"])
        # Two-way group consistency: every assistant tool_calls entry
        # has a matching tool message in this call (the compact branch
        # used to orphan the compact call itself).
        call_ids = set()
        for message in third:
            if message["role"] == "assistant":
                for call in message.get("tool_calls") or []:
                    call_ids.add(call["id"])
        for call_id in call_ids:
            self.assertIn(
                call_id,
                [m.get("tool_call_id") for m in third
                 if m["role"] == "tool"])
        # The next turn sees the same view (metadata only).
        chat_fn3, calls3 = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn3, text="third turn")
        third_turn_tools = [m for m in calls3["messages"]
                            if m["role"] == "tool"]
        self.assertNotIn("call1", [m.get("tool_call_id")
                                   for m in third_turn_tools])
        anchored = [m for m in third_turn_tools
                    if m.get("tool_call_id") == "callc1"]
        self.assertEqual(len(anchored), 1)
        self.assertIn("1 tool result(s)", anchored[0]["content"])
        self.assertNotIn("the file was missing", anchored[0]["content"])
        # The stored transcript is unchanged: every message from before
        # the turn is still there, byte-identical, plus the new ones.
        after = self.store.list_messages(self.chat["id"])
        self.assertEqual(len(after), len(before) + 6)
        for old, new in zip(before, after[:len(before)], strict=False):
            self.assertEqual(old["content"], new["content"])
            self.assertEqual(old["role"], new["role"])
            self.assertEqual(old.get("tool_call_id"),
                             new.get("tool_call_id"))

    # -- The engine-appended image strip note -----------------------------

    def _seed_image_message(self, text, attachments):
        """Store one user message with attachments directly."""
        self.store.add_message(self.chat["id"], "user", text,
                               attachments=attachments)

    def test_compact_summary_notes_stripped_images(self):
        # When the compaction also strips images from the API view (an
        # older user message with attachments exists beyond the newest
        # one), the engine appends a one-line note to the recorded
        # summary - the model's summary text stays intact above it.
        self._seed_older_tool_result()
        self._seed_image_message("first look", [
            {"name": "a.png", "mime": "image/png",
             "data": "aaaa"}])
        self._seed_image_message("second look", [
            {"name": "b.jpg", "mime": "image/jpeg",
             "data": "bbbb"}])
        responses = [
            {"content": "", "tool_calls": [{
                "id": "callc1",
                "type": "function",
                "function": {"name": "compact",
                             "arguments": json.dumps({
                                 "summary": "seeded turn",
                             })},
            }]},
            {"content": "compacted"},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        self._turn(chat_fn, text="third turn")
        compactions = self.store.list_compactions(self.chat["id"])
        self.assertEqual(len(compactions), 1)
        summary = compactions[0]["summary"]
        self.assertTrue(summary.startswith("seeded turn"))
        self.assertIn("1 image attachment(s)", summary)
        self.assertIn("stripped", summary)

    def test_compact_summary_has_no_note_when_nothing_stripped(self):
        # No older user message with attachments: the strip rule strips
        # nothing, so the summary carries no engine-appended note.
        self._seed_older_tool_result()
        self._seed_image_message("only look", [
            {"name": "a.png", "mime": "image/png",
             "data": "aaaa"}])
        responses = [
            {"content": "", "tool_calls": [{
                "id": "callc1",
                "type": "function",
                "function": {"name": "compact",
                             "arguments": json.dumps({
                                 "summary": "seeded turn",
                             })},
            }]},
            {"content": "compacted"},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        self._turn(chat_fn, text="third turn")
        compactions = self.store.list_compactions(self.chat["id"])
        self.assertEqual(len(compactions), 1)
        self.assertEqual(compactions[0]["summary"], "seeded turn")


if __name__ == "__main__":
    unittest.main()

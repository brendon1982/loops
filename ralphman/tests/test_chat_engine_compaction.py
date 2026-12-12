#!/usr/bin/env python3
"""Compaction tests for the chat engine (ralphman/chat_engine.py): the
context-pressure nudge (goal F4), the compact tool wiring (goals F2/C1),
mid-turn compaction (goal F3), and the ``build_chat_messages`` builder's
stripping rules (goals F1/F3/C2).

Split out of the former ``test_chat_engine.py`` (goal: split by area).
Shared fixtures live in ``chat_engine_helpers.py``.

Run with:  python -m unittest ralphman.tests.test_chat_engine_compaction -v
"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import chat_engine  # noqa: E402
from chat_engine_helpers import (  # noqa: E402
    SETTINGS,
    ChatEngineTestCase,
    fake_chat_fn,
)


class ChatEngineCompactionTest(ChatEngineTestCase):

    # -- Goal F4: the context-pressure nudge -------------------------------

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
        # Goal F4: turn 1 leaves a tool result behind; in turn 2 the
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
        self.assertEqual(len(after), len(before) + 4)  # user + 2x assistant + 2x tool
        for old, new in zip(before, after[:len(before)]):
            self.assertEqual(old["content"], new["content"])
            self.assertEqual(old["role"], new["role"])

    def test_compact_tool_refuses_when_nothing_compactable(self):
        # Goal C1: with zero tool results stored, the compact call is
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
        self.assertIn("the file was missing", compact_result["content"])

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
        # (user + 2x assistant + 1x tool: callc1, and the third turn's
        # user + assistant).
        after = self.store.list_messages(self.chat["id"])
        self.assertEqual(len(after), len(before) + 6)
        for old, new in zip(before, after[:len(before)]):
            self.assertEqual(old["content"], new["content"])
            self.assertEqual(old["role"], new["role"])
            self.assertEqual(old.get("tool_call_id"),
                             new.get("tool_call_id"))

    # -- Goal 68: the compaction_recorded event ---------------------------

    def _compact_turn_responses(self):
        """Turn-2 responses: one compact call over the seeded results."""
        return [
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

    def test_compaction_recorded_event_published_on_success(self):
        # Goal 68: the moment record_compaction succeeds, the engine
        # publishes compaction_recorded on the chat's bus channel with
        # the recorded ids in chronological order — so every connected
        # tab can flag the stripped tool results in place.
        import events as event_bus_module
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
        chat_fn2, _ = fake_chat_fn(self._compact_turn_responses())
        # Subscribe BEFORE the turn so the event cannot be missed.
        q = event_bus_module.bus.subscribe(self.chat["id"])
        try:
            result = self._turn(chat_fn2, text="second turn")
        finally:
            event_bus_module.bus.unsubscribe(self.chat["id"], q)
        self.assertEqual(result["reply"], "compacted")
        # Exactly one compaction_recorded event, with the recorded ids
        # in chronological order.
        events = []
        while not q.empty():
            events.append(q.get_nowait())
        recorded = [e for e in events if e["type"] == "compaction_recorded"]
        self.assertEqual(len(recorded), 1)
        self.assertEqual(recorded[0]["chatId"], self.chat["id"])
        self.assertEqual(recorded[0]["payload"]["chatId"], self.chat["id"])
        self.assertEqual(recorded[0]["payload"]["toolCallIds"],
                         ["call1", "call2"])

    def test_compaction_recorded_event_not_published_on_refusal(self):
        # Goal 68: a refused compact (nothing compactable) records
        # nothing, so no event is published.
        import events as event_bus_module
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
        q = event_bus_module.bus.subscribe(self.chat["id"])
        try:
            self._turn(chat_fn, text="only turn")
        finally:
            event_bus_module.bus.unsubscribe(self.chat["id"], q)
        recorded = []
        while not q.empty():
            event = q.get_nowait()
            if event["type"] == "compaction_recorded":
                recorded.append(event)
        self.assertEqual(recorded, [])


if __name__ == "__main__":
    unittest.main()

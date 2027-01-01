#!/usr/bin/env python3
"""Context-pressure nudge tests for the chat engine's turn loop.

When the last known prompt exceeded the token budget (``contextWindow``
minus the turn's ``max_tokens`` response cap minus the reserve — see
``shared.context_pressure.budget_threshold``) and something is
compactable, the turn injects one ephemeral user-role nudge into the
in-memory API list (the model is advised to call the compact tool — the
engine never force-compacts) and emits a ``compact_nudge_fired``
lifecycle event. The nudge is in-memory only — never persisted to the
store, never emitted as a stored ``message`` event — mirroring the
post-compact nudge.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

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
from chat_engine.context import COMPACT_NUDGE_TEXT  # noqa: E402

#: The response cap the tests thread into every turn: the budget
#: trigger line is ``SETTINGS['contextWindow'] - DEFAULT_CAP - 512``
#: (128000 - 16384 - 512 = 111104).
DEFAULT_CAP = 16384
from chat_engine_helpers import (  # noqa: E402
    SETTINGS,
    ChatEngineTestCase,
    fake_chat_fn,
)


def _nudge_text(room):
    return COMPACT_NUDGE_TEXT.format(room=room)


class ChatEngineCompactNudgeTest(ChatEngineTestCase):

    def _usage(self, prompt_tokens, completion_tokens=10):
        return {"prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens}

    def _seed_tool_result(self):
        """Seed a turn that leaves a tool result behind, so a later
        turn has something compactable (the nudge's precondition)."""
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

    def _pressure_turn(self, percent_tokens):
        """Run a turn whose every model call reports the given prompt
        token count. Returns ``(calls, events)``: the fake's recorded
        per-call message lists, and the turn's emitted
        ``(event_type, payload)`` pairs."""
        usage = self._usage(percent_tokens)
        responses = [
            {"content": "", "tool_calls": [
                {"id": "c1", "type": "function",
                 "function": {"name": "run_command",
                              "arguments": '{"command": "echo hi"}'}},
            ], "usage": usage},
            {"content": "done", "usage": usage},
        ]
        chat_fn, calls = fake_chat_fn(responses)
        events = []
        self._turn(chat_fn, text="second turn", max_tokens=DEFAULT_CAP,
                   emit=lambda event_type, payload: events.append(
                       (event_type, payload)))
        return calls, events

    def _nudge_rows(self, messages):
        return [m for m in messages
                if m.get("role") == "user"
                and (m.get("content") or "").startswith(
                    "Context has roughly ")]

    def test_nudge_fires_and_emits_lifecycle_event(self):
        # Over the budget line (128000 - 16384 - 512 = 111104) with a
        # seeded tool result: the second model call's list carries the
        # nudge, and exactly one ``compact_nudge_fired`` event rides
        # out with the chat id.
        self._seed_tool_result()
        calls, events = self._pressure_turn(111105)
        nudges = self._nudge_rows(calls["all_messages"][1])
        # (The turn threads DEFAULT_CAP; the line is 111104.)
        self.assertEqual(len(nudges), 1)
        self.assertEqual(nudges[0]["content"], _nudge_text(0))
        fired = [p for t, p in events if t == "compact_nudge_fired"]
        self.assertEqual(len(fired), 1)
        self.assertEqual(fired[0]["chatId"], self.chat["id"])

    def test_nudge_never_persisted(self):
        # The nudge exists only in the in-memory list for the duration
        # of the model call: a fresh read of the stored history after
        # the turn contains no trace of it, and no stored ``message``
        # event carried it.
        self._seed_tool_result()
        calls, events = self._pressure_turn(111105)
        self.assertEqual(len(self._nudge_rows(calls["all_messages"][1])), 1)
        stored = self.store.list_messages(self.chat["id"])
        self.assertEqual([m for m in stored
                          if (m.get("content") or "").startswith(
                              "Context has roughly ")],
                         [])
        message_events = [p for t, p in events if t == "message"]
        self.assertEqual([p for p in message_events
                          if (p.get("content") or "")
                          .startswith("Context has roughly ")], [])

    def test_no_event_below_budget_line(self):
        # Below the budget line (111104 for the default window/cap) —
        # no nudge anywhere and no lifecycle event.
        self._seed_tool_result()
        calls, events = self._pressure_turn(64000)
        for messages in calls["all_messages"]:
            self.assertEqual(self._nudge_rows(messages), [])
        self.assertNotIn("compact_nudge_fired", [t for t, _ in events])

    def test_no_event_when_nothing_compactable(self):
        # High pressure but zero tool results stored: the nudge must
        # not fire (nothing to compact) and no event is emitted.
        usage = self._usage(111200)
        responses = [{"content": "done", "usage": usage}]
        chat_fn, calls = fake_chat_fn(responses)
        events = []
        self._turn(chat_fn, max_tokens=DEFAULT_CAP,
                   emit=lambda event_type, payload: events.append(
                       (event_type, payload)))
        for messages in calls["all_messages"]:
            self.assertEqual(self._nudge_rows(messages), [])
        self.assertNotIn("compact_nudge_fired", [t for t, _ in events])

    def test_no_event_when_nudge_already_spent(self):
        # Every call reports pressure over the budget line: the nudge
        # fires once (one lifecycle event), never per call.
        self._seed_tool_result()
        # 111300 is inside the nudge band: over the line (111104) but
        # under the hard cliff (128000 - 16384 = 111616) plus the
        # appended growth, so the pre-flight check lets every call
        # through.
        usage = self._usage(111300)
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
        events = []
        self._turn(chat_fn, text="second turn", max_tokens=DEFAULT_CAP,
                   emit=lambda event_type, payload: events.append(
                       (event_type, payload)))
        fired = [p for t, p in events if t == "compact_nudge_fired"]
        self.assertEqual(len(fired), 1)
        self.assertEqual(fired[0]["chatId"], self.chat["id"])
        # The nudge is injected before the second call only — the
        # third call's snapshot carries it exactly once (the guard is
        # spent; no second injection).
        self.assertEqual(self._nudge_rows(calls["all_messages"][1]),
                         self._nudge_rows(calls["all_messages"][2]))
        self.assertEqual(len(self._nudge_rows(calls["all_messages"][1])), 1)

    def test_response_cap_moves_the_trigger_line(self):
        # 64,000 tokens (50% of the window) is quiet against the
        # default 16,384 cap (line 111104), but a 64,000 response cap
        # moves the line to 63,488 — the nudge fires. The scripted
        # prompt (63,800) sits just over the moved line while the
        # estimate (63,800 + appended growth, ~60) stays under the
        # hard cliff (128000 - 64000 = 64000).
        self._seed_tool_result()
        usage = self._usage(63800)
        responses = [
            {"content": "", "tool_calls": [
                {"id": "c1", "type": "function",
                 "function": {"name": "run_command",
                              "arguments": '{"command": "echo hi"}'}},
            ], "usage": usage},
            {"content": "done", "usage": usage},
        ]
        chat_fn, calls = fake_chat_fn(responses)
        self._turn(chat_fn, text="second turn", max_tokens=64000)
        nudges = self._nudge_rows(calls["all_messages"][1])
        self.assertEqual(len(nudges), 1)
        # Room left: 128000 - 64000 - 512 - 64000 = -512, floored to 0.
        self.assertEqual(nudges[0]["content"], _nudge_text(0))

    def test_nudge_fires_once_and_is_never_reinjected(self):
        # Every call reports pressure over the budget line: the nudge
        # fires before call 2 only — the spent guard never re-injects
        # it (calls 2 and 3 carry it exactly once each, and nothing
        # persists it).
        self._seed_tool_result()
        # 111300 is inside the nudge band: over the line (111104) but
        # under the hard cliff (128000 - 16384 = 111616) plus the
        # appended growth, so the pre-flight check lets every call
        # through.
        usage = self._usage(111300)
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
        self._turn(chat_fn, text="second turn", max_tokens=DEFAULT_CAP)
        for index in (1, 2):
            nudges = [m for m in calls["all_messages"][index]
                      if m["role"] == "user"
                      and "compact tool" in (m.get("content") or "")]
            self.assertEqual(len(nudges), 1)
        stored = [m for m in self.store.list_messages(self.chat["id"])
                  if "compact tool" in (m.get("content") or "")]
        self.assertEqual(stored, [])


if __name__ == "__main__":
    unittest.main()

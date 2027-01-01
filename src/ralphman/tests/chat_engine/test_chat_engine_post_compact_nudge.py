#!/usr/bin/env python3
"""Post-compact nudge tests for the chat engine's strip mode.

After a SUCCESSFUL strip-mode compaction, the turn appends one
ephemeral user-role reminder to the in-memory API list right after
the compact tool result: the stripped transcript the model reads is
full of action-less narration, and the reminder pattern-breaks it
into continuing with tool calls. The nudge is in-memory only — never
persisted to the store, never emitted as a stored ``message`` event.
Placeholder- and truncate-mode compactions are unchanged.
"""

import json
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
from chat_engine.context import POST_COMPACT_NUDGE_TEXT  # noqa: E402
from chat_engine_helpers import (  # noqa: E402
    SETTINGS,
    ChatEngineTestCase,
    fake_chat_fn,
)


class ChatEnginePostCompactNudgeTest(ChatEngineTestCase):

    def _compact_turn(self, mode=None, summary="the file was missing",
                      compaction=None):
        """Seed one tool result, then run a turn calling the compact
        tool. Returns ``(all_messages, events)``: the fake's recorded
        message list per model call, and the turn's emitted
        ``(event_type, payload)`` pairs. ``compaction`` selects the
        compactions list the compact tool loads (None = none, so the
        call is refused with an ``error:`` result)."""
        if compaction == "none":
            # Seed turn only: a turn that just replies carries no tool
            # result, so the compact call below has nothing to compact
            # and is refused with an ``error:`` result.
            chat_fn0, _ = fake_chat_fn([{"content": "seeded"}])
            self._turn(chat_fn0, text="seed turn")
        else:
            seed_responses = [
                {"content": "", "tool_calls": [{
                    "id": "call1", "type": "function",
                    "function": {"name": "read_file",
                                 "arguments": '{"path": "missing.txt"}'}}]},
                {"content": "seeded"},
            ]
            chat_fn1, _ = fake_chat_fn(seed_responses)
            self._turn(chat_fn1, text="seed turn")
        compact_responses = [
            {"content": "", "tool_calls": [{
                "id": "callc1", "type": "function",
                "function": {"name": "compact",
                             "arguments": json.dumps({"summary": summary})}}]},
            {"content": "done"},
        ]
        chat_fn2, calls = fake_chat_fn(compact_responses)
        events = []
        settings = SETTINGS if mode is None else dict(SETTINGS,
                                                      compactMode=mode)
        self._turn(chat_fn2, text="compact turn", settings=settings,
                   emit=lambda event_type, payload: events.append(
                       (event_type, payload)))
        return calls["all_messages"], events

    def _nudge_positions(self, messages):
        """Indices of the nudge in one model-call message list."""
        return [i for i, m in enumerate(messages)
                if m.get("role") == "user"
                and m.get("content") == POST_COMPACT_NUDGE_TEXT]

    def test_strip_mode_appends_nudge_after_compact_result(self):
        # A successful strip compact: the next model call's list carries
        # the nudge as a user message IMMEDIATELY after the compact tool
        # result.
        all_messages, _ = self._compact_turn(mode="strip")
        second_call = all_messages[1]
        positions = self._nudge_positions(second_call)
        self.assertEqual(len(positions), 1)
        compact_positions = [i for i, m in enumerate(second_call)
                             if m.get("role") == "tool"
                             and m.get("tool_call_id") == "callc1"]
        self.assertEqual(len(compact_positions), 1)
        self.assertEqual(positions[0], compact_positions[0] + 1)
        # The nudge is NOT in the seed call's list.
        self.assertEqual(self._nudge_positions(all_messages[0]), [])

    def test_strip_mode_nudge_published_as_lifecycle_event(self):
        # The nudge rides out as a ``post_compact_nudge`` lifecycle
        # event carrying the chat id — and never as a stored ``message``
        # event (that would persist + emit a synthetic user message).
        _, events = self._compact_turn(mode="strip")
        nudges = [p for t, p in events if t == "post_compact_nudge"]
        self.assertEqual(len(nudges), 1)
        self.assertEqual(nudges[0]["chatId"], self.chat["id"])
        stored_users = [p for t, p in events if t == "message"
                        and p.get("role") == "user"
                        and p.get("content") == POST_COMPACT_NUDGE_TEXT]
        self.assertEqual(stored_users, [])

    def test_placeholder_mode_appends_no_nudge(self):
        all_messages, events = self._compact_turn(mode="placeholder")
        self.assertEqual(self._nudge_positions(all_messages[1]), [])
        self.assertNotIn("post_compact_nudge",
                         [t for t, _ in events])

    def test_truncate_mode_appends_no_nudge(self):
        all_messages, events = self._compact_turn(mode="truncate")
        self.assertEqual(self._nudge_positions(all_messages[1]), [])
        self.assertNotIn("post_compact_nudge",
                         [t for t, _ in events])

    def test_failed_compact_appends_no_nudge(self):
        # Nothing compactable: the compact tool returns an ``error:``
        # result — the compact-success branch never runs, so no nudge
        # and no lifecycle event.
        all_messages, events = self._compact_turn(mode="strip",
                                                  compaction="none")
        self.assertEqual(self._nudge_positions(all_messages[1]), [])
        self.assertNotIn("post_compact_nudge",
                         [t for t, _ in events])

    def test_nudge_never_persisted(self):
        # The nudge exists only in the in-memory list for the duration
        # of the model call: a fresh read of the stored history after
        # the turn contains no trace of it.
        self._compact_turn(mode="strip")
        stored = self.store.list_messages(self.chat["id"])
        self.assertEqual([m for m in stored
                          if m.get("content") == POST_COMPACT_NUDGE_TEXT],
                         [])


if __name__ == "__main__":
    unittest.main()

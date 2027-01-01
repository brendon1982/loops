#!/usr/bin/env python3
"""``compaction_recorded`` event tests for the chat engine
(ralphman/chat_engine.py): the event published when a compaction is
recorded, and its absence when the compact tool is refused.

Split out of ``test_chat_engine_compaction.py`` (goal: split by area).
Shared fixtures live in ``chat_engine_helpers.py``.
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
from chat_engine_helpers import (  # noqa: E402
    SETTINGS,
    ChatEngineTestCase,
    fake_chat_fn,
)


class ChatEngineCompactionEventsTest(ChatEngineTestCase):

    # -- the compaction_recorded event ------------------------------------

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
        # record_compaction success publishes compaction_recorded
        # on the chat's bus channel with the recorded ids in order, so
        # every connected tab can flag the stripped tool results in place.
        import ralphman.events as event_bus_module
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
        payload = recorded[0]["payload"]
        self.assertEqual(payload["chatId"], self.chat["id"])
        # The legacy key stays the recorded tool-result ids in order.
        self.assertEqual(payload["toolCallIds"], ["call1", "call2"])
        # The additive dropped-set keys describe the view the NEXT
        # refetch builds (same derivation the refetch flagging
        # consumes): strip mode flags the fully-dropped assistant
        # bubble (seq 2 — both calls compacted) and the two stripped
        # tool rows (seq 3, 4); the assistant's edited-out entry ids
        # ride in droppedToolCallIds alongside the tool rows' ids.
        self.assertEqual(payload["compactMode"], "strip")
        self.assertEqual(payload["droppedSeqs"], [2, 3, 4])
        self.assertEqual(sorted(payload["droppedToolCallIds"]),
                         ["call1", "call1", "call2", "call2"])

    def test_compaction_recorded_event_not_published_on_refusal(self):
        # A refused compact (nothing compactable) records
        # nothing, so no event is published.
        import ralphman.events as event_bus_module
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

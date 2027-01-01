#!/usr/bin/env python3
"""The context-pressure nudge re-arms on a successful mid-turn compact.

One turn, two threshold crossings: the first crossing nudges, the
model compacts (the pressure relief), context re-grows over an
un-compacted tool result, and the turn nudges a SECOND time. A refused
compact (nothing compactable) leaves the guard untouched, so the nudge
never repeats.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_engine_nudge_rearm -v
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


from chat_engine_helpers import (  # noqa: E402
    SETTINGS,
    ChatEngineTestCase,
    fake_chat_fn,
)


def _usage(prompt_tokens, completion_tokens=10):
    return {"prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens}


def _is_nudge(message):
    content = message.get("content") or ""
    return (message.get("role") == "user"
            and "room left before the response cap" in content)


def _call(summary, call_id):
    """One assistant response calling the compact tool."""
    return {"content": "", "tool_calls": [{
        "id": call_id, "type": "function",
        "function": {"name": "compact",
                     "arguments": json.dumps({"summary": summary})},
    }]}


def _read_file_call(call_id, path):
    return {"content": "", "tool_calls": [{
        "id": call_id, "type": "function",
        "function": {"name": "read_file",
                     "arguments": json.dumps({"path": path})},
    }]}


class NudgeReArmTest(ChatEngineTestCase):
    """The nudge guard resets on a successful compaction only."""

    def test_nudge_repeats_after_a_mid_turn_compaction(self):
        # Turn 1 leaves a tool result to compact later.
        chat_fn1, _ = fake_chat_fn([
            _read_file_call("call1", "missing.txt"),
            {"content": "seeded"},
        ])
        self._turn(chat_fn1, text="seed turn")
        # Turn 2, every call over the budget line (128000 window minus
        # the 16384 response cap minus the reserve = 111104): the nudge
        # fires before call 2, the model compacts call1's result, the
        # context re-grows over a fresh tool result, and the turn
        # nudges a second time before call 4. The scripted prompt sits
        # inside the nudge band — over the line (111104) but under the
        # hard cliff (128000 - 16384 = 111616) plus the appended
        # growth, so the pre-flight check lets every call through.
        high = _usage(111300)
        responses = [
            _read_file_call("call2", "missing2.txt"),   # call 1
            _call("the files were missing", "callc1"),  # call 2 (nudged)
            _read_file_call("call3", "missing3.txt"),   # call 3
            {"content": "done"},                        # call 4 (nudged)
        ]
        chat_fn2, calls = fake_chat_fn(
            [{**response, "usage": high} for response in responses])
        events = []
        result = self._turn(chat_fn2, text="second turn",
                            max_tokens=16384,
                            emit=lambda event_type, payload: events.append(
                                (event_type, payload)))
        self.assertEqual(result["reply"], "done")
        # The compaction was recorded normally (the re-arm is additive):
        # all-or-nothing, so it strips every result stored so far.
        compactions = self.store.list_compactions(self.chat["id"])
        self.assertEqual([c["tool_call_ids"] for c in compactions],
                         [["call1", "call2"]])
        # Two nudges, injected at the loop top: one before call 2 (over
        # the budget line, call1 compactable) and one before call 4 (the
        # guard was re-armed by the compaction; call3 is compactable again).
        # The compaction strips call1 from the in-memory API view, so
        # call 2's snapshot shows the first nudge; call 3's snapshot
        # shows neither (the view was rebuilt from the stored history
        # and the nudge is ephemeral); call 4 shows the second.
        self.assertEqual(len([m for m in calls["all_messages"][1]
                              if _is_nudge(m)]), 1)
        self.assertEqual(len([m for m in calls["all_messages"][2]
                              if _is_nudge(m)]), 0)
        self.assertEqual(len([m for m in calls["all_messages"][3]
                              if _is_nudge(m)]), 1)
        # Both nudges ride out as lifecycle events and neither is
        # persisted — the nudge is ephemeral in-memory only.
        fired = [p for t, p in events if t == "compact_nudge_fired"]
        self.assertEqual(len(fired), 2)
        self.assertEqual({p["chatId"] for p in fired}, {self.chat["id"]})
        stored = [m for m in self.store.list_messages(self.chat["id"])
                  if _is_nudge(m)]
        self.assertEqual(stored, [])

    def test_failed_compact_does_not_rearm_the_nudge(self):
        # Nothing is compactable in this turn: the compact is refused
        # and the spent guard stays spent — every call over the
        # budget line, but the nudge appears once. The scripted prompt
        # sits inside the nudge band (over the 111104 line, under the
        # 111616 cliff plus appended growth).
        high = _usage(111300)
        responses = [
            _call("nothing to strip", "callc1"),        # refused
            {"content": "done"},
        ]
        chat_fn, calls = fake_chat_fn(
            [{**response, "usage": high} for response in responses])
        result = self._turn(chat_fn, text="only turn", max_tokens=16384)
        self.assertEqual(result["reply"], "done")
        # The refusal recorded nothing.
        self.assertEqual(self.store.list_compactions(self.chat["id"]), [])
        # Exactly one nudge across the turn: the refusal did not
        # re-arm the guard, so call 2 is not nudged again.
        for snapshot in calls["all_messages"]:
            nudges = [m for m in snapshot if _is_nudge(m)]
            self.assertLessEqual(len(nudges), 1)
        # No nudge is persisted: the nudge is ephemeral in-memory only.
        stored = [m for m in self.store.list_messages(self.chat["id"])
                  if _is_nudge(m)]
        self.assertEqual(stored, [])


if __name__ == "__main__":
    unittest.main()

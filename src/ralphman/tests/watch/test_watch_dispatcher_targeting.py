#!/usr/bin/env python3
"""Watch dispatcher tests: per-call delivery targeting.

One batch can park MULTIPLE watch calls in a single turn: the model
issues several ``goal_watch``/``feature_watch`` calls in one message
and the engine parks the turn with every call dangling. Each parked
call's subscription row records the originating watch call's id in its
``call_id`` column. The delivered tool result must attach against the
subscription's OWN stored call_id — not the first dangling parkable
call in the history — so a batch that parked two watches and had one
fire ends with exactly one result, correctly attributed, and the
other call still dangling. The resume is batch-scoped: the first
fired member of the batch appends its result and waits; the one
resume starts only when the last sibling delivers.

The legacy fallback: rows whose ``call_id`` is NULL (registered
before the column was recorded) keep the old dangling-scan
behaviour — the result attaches to the first dangling parkable call.

Shared fixture lifecycle via ``WatchDispatcherFixtureMixin`` (the
chat engine is never invoked; the resume entry point is a fake).

Run with:  python -m unittest ralphman.tests.watch.test_watch_dispatcher_targeting -v
"""

from __future__ import annotations

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))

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


import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from watch_dispatcher_helpers import WatchDispatcherFixtureMixin  # noqa: E402

try:
    from ralphman.chat_engine.park import dangling_parkable_calls
except ImportError:  # running with ralphman/ itself on sys.path
    from chat_engine.park import dangling_parkable_calls


def _watch_calls_in_one_message(card_ids):
    """One assistant message's ``tool_calls``: a goal watch per card.

    The engine's parking shape for a batch that parked several watch
    calls in a single turn: one assistant message carrying every call.
    """
    return [{
        "id": "call_%s" % card_id,
        "type": "function",
        "function": {
            "name": "goal_watch",
            "arguments": json.dumps({"goal_id": card_id, "until": "done"}),
        },
    } for card_id in card_ids]


class WatchDispatcherTargetingTest(WatchDispatcherFixtureMixin, unittest.TestCase):

    def test_fired_result_attaches_to_subscription_own_call_id(self):
        # Two goals watched in ONE batch: one assistant message with
        # two dangling watch calls, one pending subscription per call
        # (each row recording its own call_id). Goal B fires; the tool
        # result must attach against B's call — NOT against the first
        # dangling call in the history (A's) — and A stays dangling.
        # Batch-scoped resume: B's fire appends the result but starts
        # NO resume (the batch is open); when A fires, exactly ONE
        # resume starts.
        chat_id = self.make_chat()
        card_a = self.make_card("A")
        card_b = self.make_card("B")
        self.flush_seed_events()
        call_a = "call_%s" % card_a["id"]
        call_b = "call_%s" % card_b["id"]
        sub_a = self.subscribe(chat_id, "goal", card_a["id"], "done",
                               call_id=call_a)
        sub_b = self.subscribe(chat_id, "goal", card_b["id"], "done",
                               call_id=call_b)
        # The parked batch: one assistant message, both calls dangling.
        self.chat_store.add_message(
            chat_id, "assistant", "",
            tool_calls=_watch_calls_in_one_message(
                [card_a["id"], card_b["id"]]))

        # Goal B reaches 'done': only sub_b fires and delivers.
        self.store.move_card(card_b["id"], "done", reason="scheduler")
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card_b["id"]})
        self.assertEqual(self.consume(), 1)
        # B fired: the result is appended, but the batch is still
        # open (A is dangling) — NO resume may start mid-batch.
        self.assertTrue(self.wait_for(
            lambda: [m for m in self.chat_store.list_messages(chat_id)
                     if m["role"] == "tool"]))
        self.assertEqual(self.resume_calls, [])

        # Exactly one result so far, against sub_b's OWN call_id.
        messages = self.chat_store.list_messages(chat_id)
        results = [m for m in messages if m["role"] == "tool"]
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["tool_call_id"], call_b)
        self.assertIn("B", results[0]["content"])
        # Goal A's call is STILL dangling (its watch was not answered).
        dangling = [c["id"] for c in dangling_parkable_calls(messages)]
        self.assertEqual(dangling, [call_a])
        # And the fired subscription is the one delivered — sub_a is
        # still pending.
        self.assertEqual(self.subscription(sub_b)["status"],
                         "fired")
        self.assertEqual(self.subscription(sub_a)["status"],
                         "pending")

        # Now goal A fires: the batch settles and exactly ONE resume
        # starts, with the second result attributed to A's call.
        self.store.move_card(card_a["id"], "done", reason="scheduler")
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card_a["id"]})
        self.assertEqual(self.consume(), 1)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))
        self.assertEqual(len(self.resume_calls), 1)

        messages = self.chat_store.list_messages(chat_id)
        results = [m for m in messages if m["role"] == "tool"]
        self.assertEqual(len(results), 2)
        self.assertEqual({m["tool_call_id"] for m in results},
                         {call_a, call_b})
        # Nothing dangles after the batch settled.
        self.assertEqual(dangling_parkable_calls(messages), [])

    def test_legacy_row_with_null_call_id_falls_back_to_dangling_scan(self):
        # A legacy subscription row (NULL call_id — registered before
        # the column was recorded) against a single dangling call:
        # delivery keeps the old behaviour and attaches the result
        # against that call (the first dangling parkable call).
        chat_id = self.make_chat()
        card = self.make_card()
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        call_id = self.park_watch_call(chat_id, sub_id, "goal",
                                       card["id"], "done",
                                       call_id="call_legacy")
        self.assertIsNone(self.subscription(sub_id)["call_id"])

        self.store.move_card(card["id"], "done", reason="scheduler")
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card["id"]})
        self.assertEqual(self.consume(), 1)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))

        messages = self.chat_store.list_messages(chat_id)
        results = [m for m in messages if m["role"] == "tool"]
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["tool_call_id"], call_id)
        # Nothing dangles after the delivery.
        self.assertEqual(dangling_parkable_calls(messages), [])


if __name__ == "__main__":
    unittest.main()

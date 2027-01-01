#!/usr/bin/env python3
"""``watch_resumed`` publishing on the watch dispatcher's delivery path.

The dispatcher's client-visible contract: the chat's watch-pending
banner clears the moment a fired watch is DELIVERED — the publish
seam fires on the success delivery path only. The degrade paths
(notification queued because a turn is in flight) must stay silent:
the notification is still pending there. A failed publish never
breaks the delivery (the banner is a hint; the open/reconnect
refetch reconciles).

Fixture: ``WatchDispatcherFixtureMixin`` — real stores in temp dirs,
fake resume entry point, and an injected ``emit_fn`` recorder
(``self.emitted``) so the global SSE bus is never touched.
"""

import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))

import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from watch_dispatcher_helpers import WatchDispatcherFixtureMixin  # noqa: E402


class WatchResumedPublishTest(WatchDispatcherFixtureMixin, unittest.TestCase):
    """``watch_resumed`` publishes on success, never on degrade."""

    def _resumed_events(self):
        """All recorded watch_resumed publishes (thread-safe snapshot)."""
        with self.emit_lock:
            return [e for e in self.emitted if e[1] == "watch_resumed"]

    def test_success_delivery_publishes_watch_resumed(self):
        chat_id = self.make_chat()
        card = self.make_card()
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        self.park_watch_call(chat_id, sub_id, "goal", card["id"], "done")

        self.store.move_card(card["id"], "done", reason="scheduler")
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card["id"]})
        self.assertEqual(self.consume(), 1)

        # The chat received the resume notification...
        messages = self.chat_store.list_messages(chat_id)
        self.assertEqual([m["role"] for m in messages],
                         ["assistant", "tool"])
        # ...and the delivery published watch_resumed on the chat's
        # channel with the watch_parked payload shape (name/target/
        # until plus the chatId the client guard needs).
        self.assertTrue(self.wait_for(lambda: self._resumed_events()))
        events = self._resumed_events()
        self.assertEqual(len(events), 1)
        pub_chat, pub_type, payload = events[0]
        self.assertEqual(pub_chat, chat_id)
        self.assertEqual(pub_type, "watch_resumed")
        self.assertEqual(payload["chatId"], chat_id)
        self.assertEqual(payload["name"], "goal_watch")
        self.assertEqual(payload["target"], card["id"])
        self.assertEqual(payload["until"], "done")

        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))

    def test_mid_turn_degrade_stays_silent_until_delivered(self):
        chat_id = self.make_chat()
        card = self.make_card()
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        self.park_watch_call(chat_id, sub_id, "goal", card["id"], "done")

        # A turn is in flight: the delivery degrades to the per-chat
        # queue — the notification is still pending, so NOTHING may
        # publish (the banner must stay up).
        gate = threading.Event()
        self.start_blocking_turn(chat_id, gate)
        self.store.move_card(card["id"], "done", reason="scheduler")
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card["id"]})
        self.assertEqual(self.consume(), 1)
        self.assertEqual(self.resume_calls, [])
        self.assertEqual(self._resumed_events(), [])

        # The turn completes: the queued delivery publishes exactly
        # one watch_resumed — no more (never a duplicate banner clear).
        gate.set()
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for(
            lambda: len(self._resumed_events()) >= 1))
        self.assertTrue(self.wait_for_turn_end(chat_id))
        events = self._resumed_events()
        self.assertEqual(len(events), 1)
        pub_chat, _, payload = events[0]
        self.assertEqual(pub_chat, chat_id)

    def test_publish_failure_does_not_break_delivery(self):
        def raising_emit(chat_id, event_type, payload):
            raise RuntimeError("bus down")

        self.dispatcher._emit_fn = raising_emit
        chat_id = self.make_chat()
        card = self.make_card()
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        self.park_watch_call(chat_id, sub_id, "goal", card["id"], "done")

        self.store.move_card(card["id"], "done", reason="scheduler")
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card["id"]})
        self.assertEqual(self.consume(), 1)

        # The delivery itself succeeded despite the failed publish:
        # the tool result is stored and the resume turn ran.
        messages = self.chat_store.list_messages(chat_id)
        self.assertEqual([m["role"] for m in messages],
                         ["assistant", "tool"])
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertEqual(self.resume_calls, [chat_id])
        self.assertTrue(self.wait_for_turn_end(chat_id))


if __name__ == "__main__":
    unittest.main()

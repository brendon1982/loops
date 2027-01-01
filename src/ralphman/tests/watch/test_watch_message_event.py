#!/usr/bin/env python3
"""``message`` event publishing on the watch dispatcher's delivery path.

The delivered notification result must render LIVE in an open chat
view: the dispatcher publishes the same ``message`` event the turn
engine emits (payload ``dict(message, chatId=chat_id)``) right after
the append, on BOTH the immediate path and the queued-degrade path
(the queued result is re-appended at drain time, so its event is
published then). The degrade rollback (``_remove_notification``
un-appends the result) must publish NOTHING — a second event would
render a phantom message. A failed publish never breaks the delivery.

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


class WatchMessageEventTest(WatchDispatcherFixtureMixin, unittest.TestCase):
    """The delivery append publishes a ``message`` event; rollback does not."""

    def _message_events(self):
        """All recorded ``message`` publishes (thread-safe snapshot)."""
        with self.emit_lock:
            return [e for e in self.emitted if e[1] == "message"]

    def test_immediate_delivery_publishes_message_event(self):
        chat_id = self.make_chat()
        card = self.make_card()
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        call_id = self.park_watch_call(chat_id, sub_id, "goal",
                                       card["id"], "done")

        self.store.move_card(card["id"], "done", reason="scheduler")
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card["id"]})
        self.assertEqual(self.consume(), 1)

        # Exactly one message event for the appended tool result:
        # right chatId, right call_id, and the stored message fields
        # (the turn engine's payload shape).
        self.assertTrue(self.wait_for(lambda: self._message_events()))
        events = self._message_events()
        self.assertEqual(len(events), 1)
        pub_chat, pub_type, payload = events[0]
        self.assertEqual(pub_chat, chat_id)
        self.assertEqual(pub_type, "message")
        self.assertEqual(payload["chatId"], chat_id)
        self.assertEqual(payload["role"], "tool")
        self.assertEqual(payload["tool_call_id"], call_id)
        self.assertTrue(payload["content"])
        self.assertIn("seq", payload)
        # The stored message matches the published event.
        messages = self.chat_store.list_messages(chat_id)
        tool = messages[-1]
        self.assertEqual(tool["role"], "tool")
        self.assertEqual(tool["seq"], payload["seq"])

        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))

    def test_queued_delivery_publishes_message_event_at_drain(self):
        chat_id = self.make_chat()
        card = self.make_card()
        self.flush_seed_events()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        call_id = self.park_watch_call(chat_id, sub_id, "goal",
                                       card["id"], "done")

        # A turn is in flight: the delivery degrades to the per-chat
        # queue and the result is un-appended. The un-append rollback
        # must NOT publish (a phantom-message event), and the queueing
        # itself must not either — exactly ONE message event, at drain.
        gate = threading.Event()
        self.start_blocking_turn(chat_id, gate)
        self.store.move_card(card["id"], "done", reason="scheduler")
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card["id"]})
        self.assertEqual(self.consume(), 1)
        self.assertEqual(self.resume_calls, [])
        self.assertEqual(self._message_events(), [])

        # The turn completes: the queued delivery re-appends the
        # result and publishes its message event exactly once.
        gate.set()
        self.assertTrue(self.wait_for(
            lambda: len(self._message_events()) >= 1))
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertTrue(self.wait_for_turn_end(chat_id))
        events = self._message_events()
        self.assertEqual(len(events), 1)
        pub_chat, _, payload = events[0]
        self.assertEqual(pub_chat, chat_id)
        self.assertEqual(payload["role"], "tool")
        self.assertEqual(payload["tool_call_id"], call_id)
        messages = self.chat_store.list_messages(chat_id)
        self.assertEqual([m["role"] for m in messages],
                         ["assistant", "tool"])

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

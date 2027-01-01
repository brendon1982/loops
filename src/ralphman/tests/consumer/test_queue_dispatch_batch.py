#!/usr/bin/env python3
"""Batch-drain tests for the per-chat queue dispatch.

The batch contract (the drain half of the per-chat queue): when a
dispatch fires, the ENTIRE queue is taken in insertion order and
delivered as ONE engine turn through the ``user_messages`` seam —
not one message per turn.

Covered (the goal's proof list):

* three queued messages drain in one turn, as distinct user messages
  in insertion order;
* a busy-race requeues EVERY popped row in its original order;
* an enqueue racing the drain stays queued for the next turn;
* watch-pending blocks the whole batch;
* the stop flag is cleared exactly once per batch dispatch;
* attachments ride each row of the batch into the dispatched turn;
* the successful drain publishes ``queue_drained`` on the chat's own
  channel, the deferred (busy / watch) dispatch and the requeue
  recovery publish nothing, and a failed publish does not break the
  drain.

Shared fixtures live in ``queue_dispatch_helpers.py``.

Run with:  python -m unittest ralphman.tests.consumer.test_queue_dispatch_batch -v
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Per-module guards (network + chat-store flush + client tripwire),
# installed below. The tripwire is the invariant "nothing in a
# service-layer test reaches a real model call": the harness's fake
# engine turn must serve every dispatch, so a seam miss fails loudly
# instead of issuing an HTTP call to a real inference engine.
from ralphman.shared import (  # noqa: E402
    chat_store_guard,
    client_tripwire,
    network_guard,
)


def setUpModule():
    """Install every per-module guard (see the comment above the import)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()
    client_tripwire.setUpModule()


def tearDownModule():
    """Uninstall every per-module guard; the store guard reports leaks."""
    client_tripwire.tearDownModule()
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


from ralphman.queue_dispatch import _spawn_queued, dispatch_queued  # noqa: E402
from queue_dispatch_helpers import (  # noqa: E402
    QueueDispatchTest,
    settle,
    wait_until,
)


class QueueDispatchBatchTest(QueueDispatchTest):

    def test_batch_drains_three_messages_in_one_turn(self):
        # The batch contract: after the busy turn ends, the ENTIRE
        # queue (three messages) is delivered as ONE engine turn —
        # distinct user messages in insertion order, not three turns.
        chat_id = self._create_chat()

        def on_enter(text):
            if text == "first":
                wait_until(lambda: len(self.store.list_queued(chat_id)) >= 3)

        self._install_fake_turn(on_enter=on_enter)
        self._send(chat_id, "first")
        self.assertTrue(wait_until(lambda: self.manager.is_running(chat_id)))
        self._send(chat_id, "a")
        self._send(chat_id, "b")
        self._send(chat_id, "c")
        self.assertTrue(self._drained(chat_id))
        settle()
        # Two engine turns total: the busy one, then the batch.
        self.assertEqual(len(self.seen), 2)
        self.assertEqual(self.seen[1], ["a", "b", "c"])
        # The transcript carries every message in insertion order.
        users = [m["content"] for m in self.store.list_messages(chat_id)
                 if m["role"] == "user"]
        self.assertEqual(users, ["first", "a", "b", "c"])
        self.assertEqual(self.store.list_queued(chat_id), [])

    def test_busy_race_requeues_all_rows_in_original_order(self):
        # The race guard, batch form: when the spawn is rejected, EVERY
        # popped row goes back at the front of the queue in its
        # original order — not just the head.
        chat_id = self._create_chat()
        self.store.enqueue(chat_id, "one")
        self.store.enqueue(chat_id, "two")
        self.store.enqueue(chat_id, "three")
        # A turn slips in: the spawn (the manager's start_turn) raises
        # TurnBusyError; the drain must restore the whole batch.
        self.manager.start_turn(chat_id, lambda turn: time.sleep(0.2))
        self.assertTrue(wait_until(lambda: self.manager.is_running(chat_id)))
        self.assertFalse(dispatch_queued(self.store, chat_id, _spawn_queued))
        self.assertEqual([q["text"] for q in self.store.list_queued(chat_id)],
                         ["one", "two", "three"])

    def test_enqueue_racing_the_drain_stays_queued_for_next_turn(self):
        # An enqueue that lands while the dispatch thread is parked
        # before the drain is NOT part of the batch: the drain takes
        # the queue as it is and the late message waits for the next
        # turn. (The busy-send path's lock makes the interleave
        # impossible on the busy path; this covers the direct
        # enqueue path.)
        import ralphman.queue_dispatch as qd
        self._install_fake_turn()
        chat_id = self._create_chat()
        self.store.enqueue(chat_id, "batch one")
        self.store.enqueue(chat_id, "batch two")
        release = threading.Event()
        entered = threading.Event()
        original_drain = qd._drain_all

        def slow_drain(store, chat_id):
            # Drain first, then park before the spawn: the test's
            # enqueue lands inside the dispatch window, after the
            # batch was taken.
            items = original_drain(store, chat_id)
            entered.set()
            release.wait(5.0)
            return items

        qd._drain_all = slow_drain
        try:
            result = []
            thread = threading.Thread(
                target=lambda: result.append(
                    dispatch_queued(self.store, chat_id, _spawn_queued)),
                daemon=True)
            thread.start()
            self.assertTrue(entered.wait(5.0))
            # Lands inside the dispatch window (the dispatch thread
            # holds the lock; a direct enqueue bypasses the busy-send
            # lock). Correct behavior: queued for the next turn, not
            # folded into the batch that was already taken.
            self.store.enqueue(chat_id, "late")
            release.set()
            thread.join(5.0)
        finally:
            qd._drain_all = original_drain
        self.assertTrue(result[0])
        # The batch turn runs to completion; nothing is armed, so the
        # late message simply waits — no chained dispatch fires.
        self.assertTrue(wait_until(
            lambda: not self.manager.is_running(chat_id)))
        settle()
        self.assertEqual(self.seen, [["batch one", "batch two"]])
        self.assertEqual([q["text"] for q in self.store.list_queued(chat_id)],
                         ["late"])

    def test_watch_pending_blocks_the_whole_batch(self):
        # Watch parking, batch form: with a dangling watch call the
        # WHOLE queue waits — the dispatch leaves every row in place
        # and runs nothing.
        self._install_fake_turn()
        chat_id = self._create_chat()
        call_id = "watch_batch1"
        tool_calls = [{
            "id": call_id,
            "type": "function",
            "function": {"name": "goal_watch",
                         "arguments": json.dumps(
                             {"goal_id": "g1", "until": "done"})},
        }]
        self.store.add_message(chat_id, "assistant", "",
                               tool_calls=tool_calls)
        self.store.enqueue(chat_id, "first")
        self.store.enqueue(chat_id, "second")
        self.assertFalse(dispatch_queued(self.store, chat_id, _spawn_queued))
        self.assertEqual([q["text"] for q in self.store.list_queued(chat_id)],
                         ["first", "second"])
        self.assertEqual(self.seen, [])

    def test_stop_flag_cleared_once_per_batch_dispatch(self):
        # One clear for the whole batch: the flag is set, the drain
        # starts, and the flag is cleared exactly once (the clear call
        # count proves it — a per-message clear would fire twice).
        self._install_fake_turn()
        chat_id = self._create_chat()
        self.store.enqueue(chat_id, "a")
        self.store.enqueue(chat_id, "b")
        self.store.enqueue(chat_id, "c")
        self.manager.set_stop(chat_id)
        clears = []
        original_clear = self.manager.clear_stop

        def counting_clear(cid):
            clears.append(cid)
            return original_clear(cid)

        self.manager.clear_stop = counting_clear
        try:
            self.assertTrue(dispatch_queued(self.store, chat_id,
                                            _spawn_queued))
            # Let the spawned turn register and run before checking
            # the drain (the worker start is asynchronous); the fake
            # engine's fake turn is what records ``self.seen``.
            self.assertTrue(self._drained(chat_id))
        finally:
            self.manager.clear_stop = original_clear
        settle()
        self.assertEqual(clears, [chat_id])
        self.assertEqual(self.seen, [["a", "b", "c"]])
        self.assertFalse(self.manager.is_stop_set(chat_id))

    # -- queue_drained push events -------------------------------------------
    # The queue strip is push-driven: the successful batch drain
    # publishes ``queue_drained`` on the chat's OWN channel so every
    # open strip clears in place. The deferred paths (busy / watch
    # guards) and the requeue-on-failure recovery deliberately publish
    # nothing: the rows stay queued (or come back with new ids), so
    # there is no drain to announce.

    def _capture_queue_events(self, chat_id):
        """Subscribe to the chat's channel; return a drain helper.

        The helper returns the list of queue-typed events received
        (``queue_drained`` / ``queue_removed``) since the subscribe.
        """
        import ralphman.chat_api as chat_api
        bus = chat_api.event_bus_module.bus
        chat_q = bus.subscribe(chat_id)

        def drain():
            events = []
            while not chat_q.empty():
                event = chat_q.get_nowait()
                if event["type"].startswith("queue"):
                    events.append(event)
            return events

        return chat_q, drain

    def test_successful_drain_publishes_queue_drained(self):
        import ralphman.chat_api as chat_api
        self._install_fake_turn()
        chat_id = self._create_chat()
        chat_q, drain = self._capture_queue_events(chat_id)
        try:
            self.store.enqueue(chat_id, "a")
            self.store.enqueue(chat_id, "b")
            self.assertTrue(dispatch_queued(self.store, chat_id,
                                            _spawn_queued))
            drained = drain()
        finally:
            chat_api.event_bus_module.bus.unsubscribe(chat_id, chat_q)
            self.assertTrue(wait_until(
                lambda: not self.manager.is_running(chat_id)))
            settle()
        self.assertEqual(len(drained), 1)
        self.assertEqual(drained[0]["payload"], {"chatId": chat_id})

    def test_deferred_dispatch_publishes_no_queue_event(self):
        # The busy guard leaves the queue intact: there is no drain to
        # announce, and the strip must keep its rows.
        import ralphman.chat_api as chat_api
        self._install_fake_turn()
        chat_id = self._create_chat()
        chat_q, drain = self._capture_queue_events(chat_id)
        try:
            self.store.enqueue(chat_id, "a")
            self.manager.start_turn(chat_id, lambda turn: time.sleep(0.2))
            self.assertTrue(wait_until(
                lambda: self.manager.is_running(chat_id)))
            self.assertFalse(dispatch_queued(self.store, chat_id,
                                             _spawn_queued))
            self.assertEqual(drain(), [])
            self.assertEqual([q["text"] for q in self.store.list_queued(
                chat_id)], ["a"])
        finally:
            chat_api.event_bus_module.bus.unsubscribe(chat_id, chat_q)
            self.manager.cancel_all()
            self.manager.wait_all(timeout=5.0)

    def test_requeue_recovery_publishes_no_queue_event(self):
        # The race guard: a turn slips in between the readiness check
        # and the start, every popped row goes back (with NEW ids),
        # and nothing is announced — the client's reconnect / reconcile
        # refetches are the backstop for the re-assigned ids.
        import ralphman.chat_api as chat_api
        self._install_fake_turn()
        chat_id = self._create_chat()
        chat_q, drain = self._capture_queue_events(chat_id)
        try:
            self.store.enqueue(chat_id, "one")
            self.store.enqueue(chat_id, "two")
            self.manager.start_turn(chat_id, lambda turn: time.sleep(0.2))
            self.assertTrue(wait_until(
                lambda: self.manager.is_running(chat_id)))
            self.assertFalse(dispatch_queued(self.store, chat_id,
                                             _spawn_queued))
            self.assertEqual(drain(), [])
            self.assertEqual([q["text"] for q in self.store.list_queued(
                chat_id)], ["one", "two"])
        finally:
            chat_api.event_bus_module.bus.unsubscribe(chat_id, chat_q)
            self.manager.cancel_all()
            self.manager.wait_all(timeout=5.0)

    def test_failed_drain_publish_does_not_break_the_dispatch(self):
        # The guarded publish: a raising bus must not break the
        # successful drain — the batch still spawns its turn.
        self._install_fake_turn()
        chat_id = self._create_chat()
        self.store.enqueue(chat_id, "a")
        self.store.enqueue(chat_id, "b")
        import ralphman.chat_api as chat_api
        orig_publish = chat_api.event_bus_module.bus.publish

        def raising_publish(channel, event_type, payload):
            if event_type == "queue_drained":
                raise RuntimeError("bus exploded")
            return orig_publish(channel, event_type, payload)

        chat_api.event_bus_module.bus.publish = raising_publish
        try:
            self.assertTrue(dispatch_queued(self.store, chat_id,
                                            _spawn_queued))
            self.assertTrue(self._drained(chat_id))
        finally:
            chat_api.event_bus_module.bus.publish = orig_publish
            settle()
        self.assertEqual(self.seen, [["a", "b"]])

    def test_batch_drain_preserves_attachments_per_message(self):
        # Attachments ride each row of the batch: the engine's batch
        # seam carries them per message, in the right slot.
        self._install_fake_turn()
        chat_id = self._create_chat()
        att_b = [{"name": "b.png", "mime": "image/png", "data": "Yg=="}]
        self.store.enqueue(chat_id, "no attachments")
        self.store.enqueue(chat_id, "with attachment", att_b)
        self.assertTrue(dispatch_queued(self.store, chat_id, _spawn_queued))
        self.assertTrue(wait_until(
            lambda: not self.manager.is_running(chat_id)))
        settle()
        self.assertEqual(self.seen, [["no attachments", "with attachment"]])
        stored = [m for m in self.store.list_messages(chat_id)
                  if m["role"] == "user"]
        self.assertIsNone(stored[0].get("attachments"))
        self.assertEqual(stored[1].get("attachments"), att_b)


if __name__ == "__main__":
    unittest.main()

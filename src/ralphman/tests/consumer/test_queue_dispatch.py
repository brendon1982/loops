#!/usr/bin/env python3
"""Tests for queued-message dispatch when a chat's turn ends.

The lifecycle half of the per-chat queue (``chats.QueuedMessageOperations``
stores; :mod:`queue_dispatch` dispatches): when a chat's running turn
completes — success, failure, or stop — the queue is dispatched as a new
turn through the send path's machinery, in order.

Covered here (lifecycle; the batch-drain contract lives in
``test_queue_dispatch_batch.py``):

* queue intact when the turn fails; delete-while-queued prevents
  dispatch; the stop flag survives enqueue and is cleared at dispatch;
  watch-pending blocks the dispatch; delete of an attached queued item;
  a dispatch attempt while a turn is in flight leaves the queue intact.

Shared fixtures live in ``queue_dispatch_helpers.py``.

Run with:  python -m unittest ralphman.tests.consumer.test_queue_dispatch -v
"""

from __future__ import annotations

import json
import sys
import os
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


from ralphman.queue_dispatch import (  # noqa: E402
    _spawn_queued,
    arm_queue_dispatch,
    dispatch_queued,
)
from queue_dispatch_helpers import (  # noqa: E402
    QueueDispatchTest,
    settle,
    wait_until,
)


class QueueDispatchLifecycleTest(QueueDispatchTest):

    def test_queued_message_dispatches_in_order_after_turn_end(self):
        # The busy turn blocks in the engine until both queued
        # messages are in; the turns then run in queue order through
        # the same machinery, and the queue empties.
        chat_id = self._create_chat()

        def on_enter(text):
            if text == "first":
                wait_until(lambda: len(self.store.list_queued(chat_id)) >= 2)

        self._install_fake_turn(on_enter=on_enter)
        self._send(chat_id, "first")
        self.assertTrue(wait_until(lambda: self.manager.is_running(chat_id)))
        self._send(chat_id, "second")
        self._send(chat_id, "third")
        self.assertEqual([q["text"] for q in self.store.list_queued(chat_id)],
                         ["second", "third"])
        # The first turn finishes; the queue must drain in order.
        self.assertTrue(self._drained(chat_id))
        settle()
        # Batch drain: "second" and "third" arrive as ONE turn fed by
        # the engine's ``user_messages`` seam — distinct user messages
        # in insertion order, not two sequential turns.
        self.assertEqual(self.seen, ["first", ["second", "third"]])
        # The transcript carries every message in order.
        users = [m["content"] for m in self.store.list_messages(chat_id)
                 if m["role"] == "user"]
        self.assertEqual(users, ["first", "second", "third"])

    def test_stop_flag_cleared_at_dispatch(self):
        # Set the flag, queue a message behind a running turn: the
        # flag survives the turn's cancellation (Stop) and is cleared
        # when the queued message's turn actually starts.
        chat_id = self._create_chat()
        # The gate: the running turn waits until the test has queued
        # the message and issued the chat-level Stop, then the
        # cancellation unwinds the turn.
        started = []

        def on_enter2(text):
            if text == "running":
                wait_until(lambda: started == [True]
                           and self.manager.is_stop_set(chat_id))

        self._install_fake_turn(on_enter=on_enter2)
        self._send(chat_id, "running")
        self.assertTrue(wait_until(lambda: self.manager.is_running(chat_id)))
        self._enqueue_armed(chat_id, "queued")
        # Enqueue must NOT have cleared the flag; set it explicitly
        # (the turn is still running, the flag suppresses resume).
        self.manager.set_stop(chat_id)
        self.assertTrue(self.manager.is_stop_set(chat_id))
        # Chat-level Stop: cancel the running turn (queues survive).
        self.assertTrue(self.manager.stop_turn(chat_id))
        started.append(True)
        # The cancelled turn's completion dispatches the queued
        # message; the dispatch clears the flag (dispatch time).
        self.assertTrue(self._drained(chat_id))
        settle()
        # The single queued message drains as its own batch turn: the
        # engine still sees the batch seam with one item.
        self.assertEqual(self.seen, ["running", ["queued"]])
        self.assertFalse(self.manager.is_stop_set(chat_id))

    def test_enqueue_does_not_clear_flag_but_dispatch_does(self):
        # Split view of the decision above: enqueue keeps the flag,
        # dispatch clears it. A queued message enqueued while the
        # flag is set is dispatched once the busy turn completes,
        # and the flag is cleared at that moment.
        chat_id = self._create_chat()
        gate = []

        def on_enter(text):
            if text == "running":
                wait_until(lambda: gate == [True])

        self._install_fake_turn(on_enter=on_enter)
        self._send(chat_id, "running")
        self.assertTrue(wait_until(lambda: self.manager.is_running(chat_id)))
        self.manager.set_stop(chat_id)
        self.store.enqueue(chat_id, "queued")
        arm_queue_dispatch(chat_id)
        # Still set after enqueue (the enqueue path never clears).
        self.assertTrue(self.manager.is_stop_set(chat_id))
        gate.append(True)
        self.assertTrue(self._drained(chat_id))
        settle()
        self.assertEqual(self.seen, ["running", ["queued"]])
        # Cleared at dispatch time, when the queued turn started.
        self.assertFalse(self.manager.is_stop_set(chat_id))

    def test_queue_intact_when_turn_fails(self):
        # A FAILED turn still dispatches the queue: the queue is user
        # intent regardless of why the previous turn broke.
        # The failing turn blocks in the engine until the test has
        # queued the message; an instant raise would let the whole
        # lifecycle finish before the test could enqueue anything.
        gate = []

        def on_enter(text):
            if text == "boom":
                wait_until(lambda: gate == [True])

        self._install_fake_turn(fail_texts=("boom",), on_enter=on_enter)
        chat_id = self._create_chat()
        self._send(chat_id, "boom")
        self.assertTrue(wait_until(lambda: self.manager.is_running(chat_id)))
        self._enqueue_armed(chat_id, "after failure")
        gate.append(True)
        # The failed turn's completion dispatches the queued message,
        # which runs to success.
        self.assertTrue(self._drained(chat_id))
        settle()
        self.assertEqual(self.seen, ["boom", ["after failure"]])
        # The failure did not leak into the queue or the transcript.
        self.assertEqual(self.store.list_queued(chat_id), [])

    def test_watch_pending_does_not_dispatch(self):
        # While a watch is pending (a dangling watch call) the queue
        # waits: no dispatch happens, even at an explicit attempt.
        self._install_fake_turn()
        chat_id = self._create_chat()
        call_id = "watch_qdisp1"
        tool_calls = [{
            "id": call_id,
            "type": "function",
            "function": {"name": "goal_watch",
                         "arguments": json.dumps(
                             {"goal_id": "g1", "until": "done"})},
        }]
        self.store.add_message(chat_id, "assistant", "",
                               tool_calls=tool_calls)
        self._enqueue_armed(chat_id, "waiting for watch")
        # An explicit dispatch attempt is blocked while parked.
        self.assertFalse(dispatch_queued(self.store, chat_id, _spawn_queued))
        self.assertEqual([q["text"] for q in
                          self.store.list_queued(chat_id)],
                         ["waiting for watch"])
        self.assertEqual(self.seen, [])
        # Once the watch result lands, the dispatch goes through.
        self.store.add_message(chat_id, "tool", "Watch fired.",
                               tool_call_id=call_id)
        self.assertTrue(dispatch_queued(self.store, chat_id, _spawn_queued))
        self.assertTrue(self._drained(chat_id))
        self.assertEqual(self.seen, [["waiting for watch"]])

    def test_send_while_parked_enqueues_and_defers(self):
        # A parked chat's send takes the SAME busy path: the row
        # joins the queue (202-equivalent enqueue), no turn is
        # spawned, and the dispatcher's watch guard defers the drain
        # until the watch result lands.
        self._install_fake_turn()
        chat_id = self._create_chat()
        tool_calls = [{
            "id": "watch_send1",
            "type": "function",
            "function": {"name": "goal_watch",
                         "arguments": json.dumps(
                             {"goal_id": "g1", "until": "done"})},
        }]
        self.store.add_message(chat_id, "assistant", "",
                               tool_calls=tool_calls)
        self._send(chat_id, "queued while parked")
        self.assertEqual([q["text"] for q in self.store.list_queued(chat_id)],
                         ["queued while parked"])
        # No turn was spawned for the parked send.
        self.assertEqual(self.seen, [])
        self.assertFalse(self.manager.is_running(chat_id))
        # The watch result lands; a dispatch attempt now goes through.
        self.store.add_message(chat_id, "tool", "Watch fired.",
                               tool_call_id="watch_send1")
        self.assertTrue(dispatch_queued(self.store, chat_id, _spawn_queued))
        self.assertTrue(self._drained(chat_id))
        self.assertEqual(self.seen, [["queued while parked"]])

    def test_delete_while_queued_prevents_dispatch(self):
        # Deleting the queued message while it waits removes it: the
        # turn end dispatches nothing.
        self._install_fake_turn()
        chat_id = self._create_chat()
        gate = []

        def on_enter(text):
            if text == "first":
                wait_until(lambda: gate == [True])

        self._install_fake_turn(on_enter=on_enter)
        self._send(chat_id, "first")
        self.assertTrue(wait_until(lambda: self.manager.is_running(chat_id)))
        self.store.enqueue(chat_id, "do not send")
        rows = self.store.list_queued(chat_id)
        self.assertTrue(self.store.delete_queued(chat_id, rows[0]["id"]))
        arm_queue_dispatch(chat_id)
        gate.append(True)
        # The turn ends with an empty queue: nothing dispatches.
        self.assertTrue(self._drained(chat_id))
        settle()
        self.assertEqual(self.seen, ["first"])
        self.assertEqual(self.store.list_queued(chat_id), [])

    def test_queued_message_dispatches_with_attachments(self):
        # A queued message carrying attachments dispatches through
        # the same engine seam as a direct send: the batch seam
        # carries them per message and the queue empties.
        attachments = [{"name": "a.png", "mime": "image/png",
                        "data": "aGVsbG8="}]
        self._install_fake_turn()
        chat_id = self._create_chat()
        # Enqueue on an idle chat, then attempt the dispatch
        # explicitly (same pattern as the watch-parking test): the
        # completion hook only fires from an actual turn end.
        self.store.enqueue(chat_id, "queued image", attachments)
        self.assertTrue(dispatch_queued(self.store, chat_id, _spawn_queued))
        self.assertTrue(self._drained(chat_id))
        settle()
        # The batch seam carries the attachments per message (the
        # single-text ``user_attachments`` channel stays empty).
        self.assertEqual(self.seen, [["queued image"]])
        self.assertEqual(self.seen_attachments, [])

    def test_delete_attached_queued_item_prevents_dispatch(self):
        # Deleting a queued item that carries attachments removes it
        # like any other queued row: nothing dispatches.
        attachments = [{"name": "a.png", "mime": "image/png",
                        "data": "aGVsbG8="}]
        self._install_fake_turn()
        chat_id = self._create_chat()
        record = self.store.enqueue(chat_id, "do not send", attachments)
        self.assertEqual(record["attachments"], attachments)
        rows = self.store.list_queued(chat_id)
        self.assertTrue(self.store.delete_queued(chat_id, rows[0]["id"]))
        arm_queue_dispatch(chat_id)
        # No turn ever runs on this idle chat, so the completion hook
        # (which discards the armed flag) never fires — ``_drained``
        # could never settle here. A bounded settle covers the window
        # a spurious dispatch would take; the assertions below are
        # the real proof nothing was delivered.
        settle()
        self.assertEqual(self.seen, [])
        self.assertEqual(self.store.list_queued(chat_id), [])

    def test_dispatch_skipped_while_turn_in_flight(self):
        # The race guard: a dispatch attempt while a turn runs leaves
        # the queue intact (the busy check is the manager's own).
        self._install_fake_turn()
        chat_id = self._create_chat()
        gate = []

        def on_enter(text):
            if text == "running":
                wait_until(lambda: gate == [True])

        self._install_fake_turn(on_enter=on_enter)
        self._send(chat_id, "running")
        self.assertTrue(wait_until(lambda: self.manager.is_running(chat_id)))
        self.store.enqueue(chat_id, "queued")
        arm_queue_dispatch(chat_id)
        self.assertFalse(dispatch_queued(self.store, chat_id, _spawn_queued))
        self.assertEqual([q["text"] for q in
                          self.store.list_queued(chat_id)], ["queued"])
        gate.append(True)
        self.assertTrue(self._drained(chat_id))
        settle()
        self.assertEqual(self.seen, ["running", ["queued"]])


if __name__ == "__main__":
    unittest.main()

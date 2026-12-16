#!/usr/bin/env python3
"""Tests for queued-message dispatch when a chat's turn ends.

The lifecycle half of the per-chat queue (``chats.QueuedMessageOperations``
stores; :mod:`queue_dispatch` dispatches): when a chat's running turn
completes — success, failure, or stop — the next queued message is
dispatched as a new turn through the send path's machinery, in order.

Covered (the goal's proof list):

* queued message dispatched in order after turn end;
* stop flag cleared at dispatch (set flag, queue message, run turn,
  assert flag cleared and turn ran);
* queue intact when turn fails;
* watch-pending case does not dispatch;
* delete-while-queued prevents dispatch;
* attachments ride the queue into the dispatched turn.

The engine turn is faked via the ``chat_api.chat_engine.run_chat_turn``
injection point (the documented seam); the chat store is the real
``ChatStore`` over a sandboxed temp dir.

Run with:  python -m unittest ralphman.tests.test_queue_dispatch -v
"""

from __future__ import annotations

import json
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import chat_api  # noqa: E402
import chat_classifier  # noqa: E402
import paths  # noqa: E402
import turns as turn_manager_module  # noqa: E402
from db_template import ChatTemplateMixin  # noqa: E402
from queue_dispatch import (  # noqa: E402
    _spawn_queued,
    arm_queue_dispatch,
    dispatch_queued,
)


def wait_until(predicate, timeout=5.0, interval=0.01):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


def settle(seconds=0.3):
    """Give completion hooks and dispatch threads time to run."""
    time.sleep(seconds)


class QueueDispatchTest(ChatTemplateMixin, unittest.TestCase):
    """Dispatch after turn end, in order, with the fixed guards."""

    def setUp(self):
        # Per-test copy of the pre-migrated chat catalogue plus an
        # opened store over it (``ChatTemplateMixin`` — the schema
        # migration runs once per class, not per test).
        super().setUp()
        # The turn manager memoizes its stop store on first use; the
        # module-level manager outlives this test's sandbox, so a
        # memoized store from a previous test would be closed here.
        turn_manager_module.manager._stop_store = None
        # Point ``paths.get_chat_store()`` (what the dispatcher's hook
        # resolves) at this test's store; ``configure()`` is not run,
        # the store is swapped directly per the documented contract.
        paths.chat_store = self.store
        self.manager = turn_manager_module.manager
        self._orig_turn = chat_api.chat_engine.run_chat_turn
        self._orig_classify_fn = chat_classifier._test_chat_fn
        chat_classifier._test_chat_fn = None
        self.seen = []  # user_text of every engine turn, in order
        self.seen_attachments = []  # user_attachments of each engine turn

    def tearDown(self):
        chat_api.chat_engine.run_chat_turn = self._orig_turn
        chat_classifier._test_chat_fn = self._orig_classify_fn
        self.manager.cancel_all()
        self.manager.wait_all(timeout=5.0)
        self.manager._turns.clear()
        self.manager._completions.clear()
        self.manager._stop_store = None
        # The dispatcher's armed set is module state; empty it so one
        # test's armed chat cannot suppress the next test's arming.
        from queue_dispatch import _armed
        _armed.clear()
        paths.chat_store = None
        # (The store itself is closed and the per-test directory
        # removed by ``ChatTemplateMixin.tearDown``.)

    # -- helpers -----------------------------------------------------------

    def _create_chat(self, title="Q") -> str:
        return self.store.create_chat(title)["id"]

    def _install_fake_turn(self, on_enter=None, fail_texts=()):
        """Fake the engine: record user_text; optionally hook/block.

        ``on_enter(user_text)`` runs at the start of each engine turn
        (the test blocks there to queue messages mid-turn). Turns whose
        ``user_text`` is in ``fail_texts`` raise instead of replying.
        """
        on_enter = on_enter or (lambda text: None)

        def fake_turn(*, store, chat_id, user_text, user_attachments=None,
                      **kwargs):
            index = len(self.seen)
            self.seen.append(user_text)
            self.seen_attachments.append(user_attachments)
            on_enter(user_text)
            if user_text in fail_texts:
                raise RuntimeError("engine exploded on %r" % user_text)
            store.add_message(chat_id, "user", user_text)
            store.add_message(chat_id, "assistant", "reply-%d" % index)
            return {"reply": "reply-%d" % index}

        chat_api.chat_engine.run_chat_turn = fake_turn

    def _send(self, chat_id, text):
        chat_api.send_chat_message(chat_id, text)

    def _enqueue_armed(self, chat_id, text, attachments=None):
        """Queue a message and arm the dispatcher (as send does)."""
        self.store.enqueue(chat_id, text, attachments)
        arm_queue_dispatch(chat_id)

    def _drained(self, chat_id):
        return wait_until(
            lambda: not self.manager.is_running(chat_id)
            and not self.store.list_queued(chat_id))

    # -- tests -------------------------------------------------------------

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
        self.assertEqual(self.seen, ["first", "second", "third"])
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
        self.assertEqual(self.seen, ["running", "queued"])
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
        self.assertEqual(self.seen, ["running", "queued"])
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
        self.assertEqual(self.seen, ["boom", "after failure"])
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
        self.assertTrue(wait_until(
            lambda: not self.manager.is_running(chat_id)))
        self.assertEqual(self.seen, ["waiting for watch"])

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
        # the same engine seam as a direct send: the turn receives
        # ``user_attachments`` and the queue empties.
        attachments = [{"name": "a.png", "mime": "image/png",
                        "data": "aGVsbG8="}]
        self._install_fake_turn()
        chat_id = self._create_chat()
        # Enqueue on an idle chat, then attempt the dispatch
        # explicitly (same pattern as the watch-parking test): the
        # completion hook only fires from an actual turn end.
        self.store.enqueue(chat_id, "queued image", attachments)
        self.assertTrue(dispatch_queued(self.store, chat_id, _spawn_queued))
        self.assertTrue(wait_until(
            lambda: not self.manager.is_running(chat_id)))
        settle()
        self.assertEqual(self.seen, ["queued image"])
        self.assertEqual(self.seen_attachments, [attachments])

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
        self.assertTrue(self._drained(chat_id))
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
        self.assertEqual(self.seen, ["running", "queued"])


if __name__ == "__main__":
    unittest.main()

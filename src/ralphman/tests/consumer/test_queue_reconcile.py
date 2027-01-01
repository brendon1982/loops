#!/usr/bin/env python3
"""Reconciliation tests: mid-turn injection vs. the end-of-turn drain.

The two delivery paths must be ONE lifecycle, never two competing
ones:

* **Injection** (``chat_engine.run_chat_turn``'s ``drain_queued``
  seam): at every injection boundary — loop top, after each complete
  tool batch — the whole queue is popped (the store's shared
  ``drain_queued`` helper) and delivered mid-turn.
* **End-of-turn dispatch** (:mod:`queue_dispatch`): the FALLBACK for
  whatever could NOT be injected — enqueued during the final model
  call (no later boundary exists), enqueued after the last boundary,
  or deferred while the turn parks on a watch call.

Because both paths pop through the same atomic
``chats.QueuedMessageOperations.drain_queued`` (delete under the
store's per-chat lock), a row can leave the queue through exactly
ONE of the two paths — no double delivery, no loss. These tests
exercise the real wiring end to end (the real ``send_chat_message``
and the real engine, with the model faked through the engine's
``chat_fn`` seam) and assert each scenario delivers exactly once.

The model is faked at the engine's ``chat_fn`` seam: the production
kwargs block built by ``_run_engine_turn`` runs unchanged, with the
test's ``chat_fn`` added — so the store, the turn manager, the
injection boundaries, the completion hook, and the dispatcher are all
real code paths.

Run with:  python -m unittest ralphman.tests.consumer.test_queue_reconcile -v
"""

from __future__ import annotations

import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Per-module guards (network + chat-store flush + client tripwire),
# installed below. The tripwire is the invariant "nothing in a
# service-layer test reaches a real model call": this module runs the
# REAL engine with the model faked through its ``chat_fn`` seam, so a
# seam miss fails loudly instead of issuing an HTTP call to a real
# inference engine (the setUp neutralises the harness fake on top).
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


import ralphman.chat_api  # noqa: E402
chat_api = ralphman.chat_api  # noqa: F811
import ralphman.chat_engine  # noqa: E402
chat_engine = ralphman.chat_engine  # noqa: F811
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
from queue_dispatch_helpers import (  # noqa: E402
    QueueDispatchTest,
    settle,
    wait_until,
)

#: The real engine entry point, captured at import time before the
#: shared harness can swap ``chat_api.chat_engine``'s ``run_chat_turn``:
#: these tests exercise the REAL injection boundaries and the REAL
#: end-of-turn fallback.
_REAL_ENGINE_TURN = chat_engine.run_chat_turn


def _write_call(call_id):
    """One ``write_file`` tool call (real registry tool, temp workspace)."""
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": "write_file",
                     "arguments": '{"path": "note_%s.txt", "content": "%s"}'
                     % (call_id, call_id)},
    }


class InjectionFallbackReconcileTest(QueueDispatchTest):
    """The reconciliation scenarios, asserted exactly-once."""

    def setUp(self):
        super().setUp()
        # Neutralise the harness's fake engine: this module tests the
        # REAL engine against the REAL dispatch fallback.
        chat_api.chat_engine.run_chat_turn = _REAL_ENGINE_TURN
        # The real ``write_file`` tool calls in the faked model's tool
        # batches resolve their workspace from ``paths.ROOT_DIR``
        # (``_run_engine_turn``'s kwargs block); the process working
        # directory is the repo root, so the writes are sandboxed to
        # this test's temp dir and the original value restored.
        self._orig_root = paths.ROOT_DIR
        paths.ROOT_DIR = self.tmpdir

    def tearDown(self):
        paths.ROOT_DIR = self._orig_root
        super().tearDown()

    # -- helpers -----------------------------------------------------------

    def _send_real(self, chat_id, text):
        """Send through the real API path (engine seams included)."""
        chat_api.send_chat_message(chat_id, text)

    def _model_seam(self, responses, on_call):
        """Inject a test model through the engine's ``chat_fn`` seam.

        The production kwargs builder (``_run_engine_turn``) is left
        untouched — the store, the turn manager, the injection
        boundaries, the completion hook, and the dispatcher all run
        as real code. The fake model is added at the engine entry
        point (``run_chat_turn``); ``on_call(messages, call_no)``
        runs inside every model call before the response returns.

        Calls are counted over the WHOLE TEST, never per turn: a
        follow-up dispatch turn is a fresh engine entry that runs the
        model loop again, and resetting the counter per entry would
        replay the scenario's mid-call enqueues on every follow-up —
        an unbounded dispatch chain.
        """
        counter = {"count": 0}

        def chat_fn(base_url, api_key, model, messages, **kwargs):
            counter["count"] += 1
            on_call(messages, counter["count"])
            return responses[min(counter["count"] - 1, len(responses) - 1)]

        def run_chat_turn(**kwargs):
            # Always keyword-only at the production call site; the
            # test's fake overrides any caller-supplied model.
            kwargs["chat_fn"] = chat_fn
            return _REAL_ENGINE_TURN(**kwargs)

        # ``chat_api`` imports the engine module itself, so patching
        # ``chat_api.chat_engine`` patches the module the real
        # ``_run_engine_turn`` resolves ``run_chat_turn`` through.
        # The wrapper IS the harness's documented engine seam
        # (``queue_dispatch_helpers`` installs the fake turn on the
        # same attribute); ``setUp`` neutralises it with the real
        # engine and ``tearDown`` restores the harness's fake.
        chat_api.chat_engine.run_chat_turn = run_chat_turn
        return counter

    def _wait_for_followup(self, chat_id, original_turn):
        """Wait until a NEW turn object has been registered for the chat.

        ``_drained`` polls the running flag and the armed set, both of
        which can flip before the dispatch thread has spawned the
        follow-up turn — a follow-up then starts AFTER the test
        inspected the transcript. The manager's registry holds one
        Turn per chat, replaced by every new start: waiting for the
        object identity to change makes the follow-up's own start
        visible before the exactly-once assertions run.
        """
        return wait_until(
            lambda: self.manager.get_turn(chat_id) is not original_turn)

    def _user_texts(self, chat_id):
        return [m["content"] for m in self.store.list_messages(chat_id)
                if m["role"] == "user"]

    # -- scenario 1: injection wins, no second delivery --------------------

    def test_injected_message_not_drained_again_at_turn_end(self):
        # The record is enqueued while the FIRST model call is in
        # flight (busy path: enqueued, turn running); the post-batch
        # boundary injects it (one stop-flag clear). At turn end the
        # fallback finds an EMPTY queue: the message is in the
        # transcript exactly once.
        chat_id = self._create_chat()
        responses = [
            {"content": "", "tool_calls": [_write_call("call1")]},
            {"content": "done"},
        ]
        injected_seen = threading.Event()
        release = threading.Event()

        def on_call(messages, call_no):
            if call_no == 1:
                # Enqueued while the model call is in flight; the
                # boundary after the tool batch must deliver it.
                self._send_real(chat_id, "mid-batch")
            elif call_no == 2:
                # The SECOND call starts only after the boundary ran:
                # gate it here so the test can inspect the state while
                # the first turn is still running — the fallback
                # provably cannot have taken anything yet.
                injected_seen.set()
                release.wait(5.0)

        self._model_seam(responses, on_call)
        self._send_real(chat_id, "hello")
        # The turn object is registered asynchronously (the manager
        # spawns a worker thread): capture the identity the follow-up
        # comparison is measured against only once it exists.
        self.assertTrue(
            wait_until(lambda: self.manager.get_turn(chat_id) is not None),
            "no turn was ever registered for the chat")
        original_turn = self.manager.get_turn(chat_id)
        self.assertTrue(
            injected_seen.wait(5.0),
            "the turn never reached the post-injection model call")
        # The boundary popped the WHOLE queue: nothing is left for the
        # end-of-turn fallback — and the first turn is still running,
        # so no dispatch could have taken it.
        self.assertEqual(self.store.list_queued(chat_id), [])
        self.assertTrue(self.manager.is_running(chat_id))
        # The state above is inspected while the second model call is
        # gated; release it now so the turn can finish. Without this
        # the gate's own 5s timeout races the test's wait timeout.
        release.set()
        self.assertTrue(
            wait_until(
                lambda: any(m["role"] == "assistant"
                            and m["content"] == "done"
                            for m in self.store.list_messages(chat_id))),
            "the turn never reached its final reply")
        self.assertTrue(
            wait_until(
                lambda: not self.manager.is_running(chat_id)
                and not self.store.list_queued(chat_id)),
            "the turn end never settled with an empty queue")
        settle()
        # Exactly one turn ran for the chat: the turn-end fallback
        # found an empty queue and spawned no follow-up.
        self.assertIs(self.manager.get_turn(chat_id), original_turn)
        # Exactly once: one user message with the text, no dispatch
        # turn, and the transcript order is intact.
        self.assertEqual(self._user_texts(chat_id),
                         ["hello", "mid-batch"])
        self.assertEqual([m["role"] for m in self.store.list_messages(chat_id)],
                         ["user", "assistant", "tool", "user", "assistant"])

    def test_injection_clears_stop_flag_once(self):
        # The injection counts as "the user has spoken": the flag is
        # cleared at injection time (boundary), exactly once for the
        # batch — the same rule the dispatch-time clear follows.
        # The spy records every clear; the assertion allows exactly
        # the three legitimate ones (the initial send's own clear,
        # the injection batch's once-per-batch clear, the follow-up
        # direct send's clear) — never one per injected message.
        chat_id = self._create_chat()
        responses = [
            {"content": "", "tool_calls": [_write_call("call1")]},
            {"content": "done"},
        ]
        queued = threading.Event()
        cleared = []
        orig_clear = self.manager.clear_stop

        def spy_clear(cid):
            cleared.append(cid)
            orig_clear(cid)

        self.manager.clear_stop = spy_clear
        try:
            def on_call(messages, call_no):
                if call_no == 1:
                    self.manager.set_stop(chat_id)
                    self._send_real(chat_id, "mid-batch")
                    queued.set()

            self._model_seam(responses, on_call)
            self._send_real(chat_id, "hello")
            self.assertTrue(queued.wait(5.0))
            self.assertTrue(
                wait_until(
                    lambda: "mid-batch" in self._user_texts(chat_id)
                    and not self.manager.is_stop_set(chat_id)))
            self.assertTrue(
                wait_until(
                    lambda: not self.manager.is_running(chat_id)
                    and not self.store.list_queued(chat_id)))
            settle()
            # One more direct send: the send path clears the flag as
            # its own "user has spoken" action. The follow-up turn
            # must not clear it again — nothing was injected for it.
            # (The spy above also recorded the initial send's clear.)
            self._send_real(chat_id, "plain")
            self.assertTrue(
                wait_until(
                    lambda: "plain" in self._user_texts(chat_id)
                    and not self.manager.is_running(chat_id)))
            self.assertTrue(
                wait_until(lambda: not self.store.list_queued(chat_id)))
            settle()
        finally:
            self.manager.clear_stop = orig_clear
        # Exactly three clears: the initial send, the injection
        # batch (once, not per message), and the direct send after
        # it. No per-message clears.
        self.assertEqual(cleared, [chat_id, chat_id, chat_id])
        self.assertFalse(self.manager.is_stop_set(chat_id))

    # -- scenario 2: the end-of-turn drain is the fallback ------------------

    def test_message_enqueued_during_final_call_drains_at_turn_end(self):
        # The record lands during the FINAL model call — no later
        # boundary exists in a tool-less reply, so the injection
        # cannot take it. The end-of-turn dispatch is the fallback:
        # the queue empties and the message runs as exactly one
        # follow-up turn.
        chat_id = self._create_chat()
        responses = [{"content": "done"}, {"content": "follow-up"}]

        def on_call(messages, call_no):
            if call_no == 1:
                # Enqueued WHILE the final model call is in flight:
                # the loop-top boundary already ran, and this reply
                # carries no tool calls — there is no next boundary.
                self._send_real(chat_id, "fallback")

        self._model_seam(responses, on_call)
        self._send_real(chat_id, "hello")
        # Registered asynchronously (worker thread spawn): capture the
        # identity the follow-up comparison runs against only once it
        # exists — otherwise ``original_turn`` is None and a turn that
        # never re-spawned would still satisfy the identity check.
        self.assertTrue(
            wait_until(lambda: self.manager.get_turn(chat_id) is not None),
            "no turn was ever registered for the chat")
        original_turn = self.manager.get_turn(chat_id)
        self.assertTrue(
            self._wait_for_followup(chat_id, original_turn),
            "the fallback dispatch never spawned a follow-up turn")
        self.assertTrue(
            self._drained(chat_id),
            "the fallback dispatch never drained the queue")
        settle()
        # Exactly once, in order: the injected path never saw it, the
        # fallback turn delivered it as its own batch.
        self.assertEqual(self._user_texts(chat_id), ["hello", "fallback"])
        self.assertEqual(
            [m["content"] for m in self.store.list_messages(chat_id)
             if m["role"] == "assistant"],
            ["done", "follow-up"])

    # -- scenario 3: the watch-parked chat ----------------------------------

    def test_watch_parked_enqueue_delivered_once_after_resume(self):
        # The chat is parked: the history carries a dangling watch
        # call (the parked turn's call, no result yet). A message sent
        # while parked takes the busy path (enqueue — a user message
        # must not wedge between the call and its result). The queued
        # message waits: injection defers while the history dangles,
        # and end-of-turn dispatch defers too. When the watch result
        # lands, the dispatcher's resume turn injects it at its
        # loop-top boundary (no longer dangling) — delivered exactly
        # once.
        chat_id = self._create_chat()
        # Seed the parked state exactly as the engine leaves it after
        # a parking turn (user, assistant carrying the watch call):
        # the call is never executed here, so the chat stays parked
        # from the resume turn's very first loop-top check.
        watch_call = {
            "id": "watch1",
            "type": "function",
            "function": {"name": "feature_watch",
                         "arguments": '{"feature_id": "f-1"}'},
        }
        self.store.add_message(chat_id, "user", "hello")
        self.store.add_message(chat_id, "assistant", "watching",
                               tool_calls=[watch_call])

        # While parked a send takes the SAME busy path (enqueue +
        # arm): the message waits in the queue for the resume turn —
        # it is never wedged between the call and its result.
        self._send_real(chat_id, "while parked")
        self.assertEqual([item["text"] for item in
                          self.store.list_queued(chat_id)],
                         ["while parked"])

        responses = [{"content": "resumed"}]
        self._model_seam(responses, lambda messages, call_no: None)

        # The watch result lands (what the watch dispatcher does:
        # append the tool result against the parked call's id).
        self.store.add_message(
            chat_id, "tool", "Watch satisfied: the feature shipped.",
            tool_call_id="watch1")

        # The dispatcher resumes through the same engine wiring
        # (drain + stop-flag seams live). The loop-top boundary is no
        # longer dangling-guarded: the queued message injects there.
        chat_api.resume_chat_turn(chat_id)
        self.assertTrue(
            wait_until(
                lambda: any(m["role"] == "assistant"
                            and m["content"] == "resumed"
                            for m in self.store.list_messages(chat_id))),
            "the resume turn never reached its reply")
        self.assertTrue(
            wait_until(
                lambda: not self.manager.is_running(chat_id)
                and not self.store.list_queued(chat_id)),
            "the resume turn end never settled with an empty queue")
        settle()
        # Delivered exactly once, by the injection boundary: the queue
        # emptied at injection (the end-of-turn fallback found nothing
        # and spawned no follow-up), and the transcript order is the
        # parked pair, the injected user message, then the reply.
        self.assertEqual(self.store.list_queued(chat_id), [])
        self.assertEqual(
            self._user_texts(chat_id), ["hello", "while parked"])
        self.assertEqual(
            [m["role"] for m in self.store.list_messages(chat_id)],
            ["user", "assistant", "tool", "user", "assistant"])

    # -- scenario 4: the race never loses or duplicates --------------------

    def test_enqueue_racing_final_call_is_never_lost_or_duplicated(self):
        # The message is enqueued from a racing thread while the
        # final model call runs — it may land just before the turn's
        # completion hook runs or just after; either way the
        # end-of-turn fallback owns it (a tool-less turn has no later
        # boundary) and delivers it exactly once.
        chat_id = self._create_chat()
        entered = threading.Event()
        release = threading.Event()
        responses = [{"content": "done"}, {"content": "follow-up"}]

        def racer():
            entered.set()
            release.wait(5.0)
            self._send_real(chat_id, "raced")

        def on_call(messages, call_no):
            if call_no == 1:
                thread = threading.Thread(target=racer, daemon=True)
                thread.start()
                self.assertTrue(entered.wait(5.0))
                # The enqueue happens while the model call is in
                # flight; give the racer a moment either way.
                release.set()
                thread.join(5.0)

        self._model_seam(responses, on_call)
        self._send_real(chat_id, "hello")
        # Registered asynchronously (worker thread spawn) — capture
        # the identity only once it exists (see the scenario-2 note).
        self.assertTrue(
            wait_until(lambda: self.manager.get_turn(chat_id) is not None),
            "no turn was ever registered for the chat")
        original_turn = self.manager.get_turn(chat_id)
        self.assertTrue(
            self._wait_for_followup(chat_id, original_turn),
            "the fallback dispatch never spawned a follow-up turn")
        self.assertTrue(self._drained(chat_id))
        settle()
        self.assertEqual(self.store.list_queued(chat_id), [])
        # Exactly one occurrence — no lost message, no duplicate.
        self.assertEqual(
            self._user_texts(chat_id).count("raced"), 1)
        self.assertEqual(self._user_texts(chat_id), ["hello", "raced"])


if __name__ == "__main__":
    unittest.main()

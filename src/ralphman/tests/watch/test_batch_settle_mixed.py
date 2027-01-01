#!/usr/bin/env python3
"""Batch-scoped settle: a watch + subagent batch resumes exactly once.

The delivery contract (``ralphman/chat_engine/batch_settle.py``): one
assistant message may announce calls of BOTH families; the chat resumes
exactly once, only after every announced call has a tool result — the
subagent digest delivery and the watch delivery run the SAME settle
check over the message table, and the order in which the members
deliver must not matter.

The subagent side is driven through ``deliver_if_batch_settled`` (its
worker hook entry point); the watch side through the real dispatcher's
fire + delivery path. The chat engine is never invoked: the resume
entry points are recorded fakes.

Run with:  python -m unittest ralphman.tests.watch.test_batch_settle_mixed -v
"""

from __future__ import annotations

import json
import os
import pathlib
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
    import ralphman.chat_engine.tool_batch as tool_batch
except ImportError:  # running with ralphman/ itself on sys.path
    import chat_engine.tool_batch as tool_batch

try:
    from ralphman.subagent.parking import deliver_if_batch_settled
except ImportError:  # running with ralphman/ itself on sys.path
    from subagent.parking import deliver_if_batch_settled


def _watch_call(call_id, goal_id):
    """One dangling ``goal_watch`` announcement (engine parking shape)."""
    return {"id": call_id, "type": "function",
            "function": {"name": "goal_watch",
                         "arguments": json.dumps(
                             {"goal_id": goal_id, "until": "done"})}}


def _subagent_call(call_id):
    """One dangling ``subagent`` announcement (engine parking shape)."""
    return {"id": call_id, "type": "function",
            "function": {"name": "subagent",
                         "arguments": json.dumps({"brief": "do the thing"})}}


class MixedBatchSettleTest(WatchDispatcherFixtureMixin, unittest.TestCase):
    """One assistant message, both families, exactly one resume."""

    def setUp(self):
        super().setUp()
        # The subagent delivery's event recorder (the watch side has
        # the fixture's ``emitted`` list).
        self.subagent_events = []

    def deliver_subagents(self):
        """Run the subagent hook entry point for the test chat."""
        return deliver_if_batch_settled(
            self.chat_store, self.chat_id,
            lambda chat_id, event, payload:
                self.subagent_events.append((chat_id, event, payload)),
            resume_fn=lambda chat_id: self.resume_calls.append(chat_id))

    def park_mixed_batch(self):
        """One assistant message announcing watch A + subagent S.

        The watch subscription is registered for A with its own
        call_id (the delivery attributes the result against it); the
        subagent call gets its running run record (the delivery
        matches it by stored ``tool_call_id``).
        """
        chat_id = self.make_chat()
        self.chat_id = chat_id
        card = self.make_card("A")
        self.flush_seed_events()
        watch_call_id = "call_watch"
        sub_call_id = "call_sub"
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done",
                                call_id=watch_call_id)
        run = self.chat_store.create_subagent_run(
            chat_id, "do the thing", tool_call_id=sub_call_id)
        self.chat_store.add_message(
            chat_id, "assistant", "",
            tool_calls=[_watch_call(watch_call_id, card["id"]),
                        _subagent_call(sub_call_id)])
        return chat_id, card, sub_id, watch_call_id, sub_call_id, run

    def fire_watch(self, card):
        """Move the watched card to 'done' and run one dispatcher pass."""
        self.store.move_card(card["id"], "done", reason="scheduler")
        events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
                                      {"cardId": card["id"]})
        self.assertEqual(self.consume(), 1)

    def test_watch_then_subagent_resumes_exactly_once(self):
        chat_id, card, sub_id, watch_call_id, sub_call_id, run = (
            self.park_mixed_batch())

        # The watch fires first: its result appends, but the subagent
        # call is still dangling — the batch is open, no resume.
        self.fire_watch(card)
        self.assertTrue(self.wait_for(
            lambda: [m for m in self.chat_store.list_messages(chat_id)
                     if m.get("role") == "tool"
                     and m.get("tool_call_id") == watch_call_id]))
        self.assertEqual(self.resume_calls, [])

        # The subagent run finishes: the digest appends, the batch
        # settles, and the ONE resume starts.
        self.chat_store.finish_subagent_run(
            run["id"], status="complete", report={"summary": "done"})
        self.assertTrue(self.deliver_subagents())
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertEqual(len(self.resume_calls), 1)
        self.assertEqual(self.resume_calls, [chat_id])

        # Both results landed, attributed to their own call ids.
        results = [m for m in self.chat_store.list_messages(chat_id)
                   if m.get("role") == "tool"]
        self.assertEqual({m.get("tool_call_id") for m in results},
                         {watch_call_id, sub_call_id})
        # And exactly one subagent_resumed banner (the settle gate).
        banners = [e for e in self.subagent_events if e[1] == "subagent_resumed"]
        self.assertEqual(len(banners), 1)

    def test_mixed_parkable_and_non_parkable_batch(self):
        # Scope boundary (no rejection rule for mixed batches):
        # non-parkable calls in a batch with a watch call still
        # execute and append their results immediately; the watch
        # call parks; and the settle logic must not regress that
        # shape — the one resume starts exactly when the watch
        # delivers (the non-parkable sibling's result is already in
        # the history and does not hold the batch open).
        chat_id = self.make_chat()
        self.chat_id = chat_id
        card = self.make_card("A")
        self.flush_seed_events()
        watch_call_id = "call_watch"
        note = os.path.join(self.tmpdir, "note.txt")
        tool_calls = [
            {"id": watch_call_id, "type": "function",
             "function": {"name": "goal_watch",
                          "arguments": json.dumps(
                              {"goal_id": card["id"], "until": "done"})}},
            {"id": "call_write", "type": "function",
             "function": {"name": "write_file",
                          "arguments": json.dumps(
                              {"path": note, "content": "hi"})}},
        ]
        board_path = self.store.board_path

        def add_message(role, content, **kwargs):
            return self.chat_store.add_message(chat_id, role, content,
                                               **kwargs)

        def tool_kwargs_fn(call_id):
            return {"board_path": board_path, "chat_id": chat_id,
                    "tool_call_id": call_id}

        view = [{"role": "user", "content": "watch this"}]
        run_batch = tool_batch.make_batch_executor(
            store=self.chat_store, chat_id=chat_id,
            settings={}, messages=view,
            workspace=pathlib.Path(self.tmpdir),
            shell=["cmd", "/c"], shell_kind="cmd",
            command_timeout=30, max_output=102400,
            add_message=add_message,
            emit=lambda event_type, payload: None,
            tool_kwargs_fn=tool_kwargs_fn,
            tool_result_images=False,
            should_cancel=lambda: False,
            refresh_history=lambda: None,
            rebuild_messages=lambda history: list(history),
            state_box={"compactions": []})
        outcome = run_batch(tool_calls)

        # The batch parked on the watch; the non-parkable sibling
        # executed, appended its result, and left no side effect on
        # the settle path.
        self.assertTrue(outcome.get("parked"))
        results = [m for m in self.chat_store.list_messages(chat_id)
                   if m.get("role") == "tool"]
        self.assertEqual([m.get("tool_call_id") for m in results],
                         ["call_write"])
        self.assertTrue(os.path.exists(note))
        self.assertEqual(self.resume_calls, [])

        # The watch call's dispatch registered its subscription
        # (the scan found no duplicate). The watch fires: the batch
        # settles (the only dangling member is the watch call) and
        # exactly ONE resume starts.
        self.fire_watch(card)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertEqual(len(self.resume_calls), 1)
        self.assertEqual(self.resume_calls, [chat_id])

    def test_subagent_then_watch_resumes_exactly_once(self):
        # The delivery order is inverted: the subagent delivers FIRST
        # (its digest appends, the watch sibling still dangles — the
        # batch is open, no resume), then the watch fires and its
        # delivery runs the settle check: exactly ONE resume.
        chat_id, card, sub_id, watch_call_id, sub_call_id, run = (
            self.park_mixed_batch())

        self.chat_store.finish_subagent_run(
            run["id"], status="complete", report={"summary": "done"})
        # The hook fires, but the resume is held back by the watch.
        self.assertFalse(self.deliver_subagents())
        self.assertEqual(self.resume_calls, [])
        self.assertTrue(self.wait_for(
            lambda: [m for m in self.chat_store.list_messages(chat_id)
                     if m.get("role") == "tool"
                     and m.get("tool_call_id") == sub_call_id]))
        self.assertEqual(self.resume_calls, [])

        self.fire_watch(card)
        self.assertTrue(self.wait_for(lambda: self.resume_calls))
        self.assertEqual(len(self.resume_calls), 1)
        self.assertEqual(self.resume_calls, [chat_id])

        results = [m for m in self.chat_store.list_messages(chat_id)
                   if m.get("role") == "tool"]
        self.assertEqual({m.get("tool_call_id") for m in results},
                         {watch_call_id, sub_call_id})


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Delivery tests for :mod:`ralphman.subagent.parking`.

Covers the parked-batch delivery contract: a parked chat's subagent
batch settles (no run ``running``) → ONE digest tool result per
dangling subagent call (matched by stored ``tool_call_id``), a single
``subagent_resumed`` event, and exactly ONE resume call. Also: a
still-running batch is a no-op, unmatched dangling calls never get a
result, and a vanished chat is quiet.

Everything is in-memory: the store is the shared template harness, the
``emit``/``resume_fn`` seams are recorded lists — no events log, no
chat engine, no network, no real data dir.

Run with:  python -m unittest ralphman.tests.subagent.test_subagent_parking -v
"""

import os
import shutil
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_HERE, ".."))
sys.path.insert(0, os.path.join(_HERE, "..", "migrations"))
# The tree root hosts the shared helper modules (chats_helpers).
sys.path.insert(0, _HERE)

try:
    from ralphman import migrations  # noqa: F401
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import migrations  # noqa: F401

import chat_migrations  # noqa: E402,F401  (registers the schemas)
from chats_helpers import ChatNotFoundError, ChatStore, ChatTemplateMixin  # noqa: E402

from shared import network_guard  # noqa: E402


def setUpModule():
    """Install the fail-fast network guard (AGENTS.md requirement)."""
    network_guard.setUpModule()


def tearDownModule():
    """Restore the real ``socket.create_connection``."""
    network_guard.tearDownModule()

from ralphman.subagent.parking import deliver_if_batch_settled  # noqa: E402


def _assistant_call(call_id: str, name: str = "subagent") -> dict:
    """One bare tool-call dict for an assistant ``tool_calls`` list."""
    return {"id": call_id,
            "function": {"name": name, "arguments": "{}"}}


class SubagentDeliveryTests(ChatTemplateMixin, unittest.TestCase):
    """The settled-batch delivery: results, events, one resume."""

    def setUp(self):
        super().setUp()
        self.chat_id = self.store.create_chat("Parent")["id"]
        self.events = []

    def emit(self, chat_id, event, payload):
        self.events.append((chat_id, event, payload))

    def finish(self, run, status="complete", **report_fields):
        self.store.finish_subagent_run(
            run["id"], status=status, report=report_fields or None)
        return run

    def deliver(self, run_id=None):
        return deliver_if_batch_settled(
            self.store, self.chat_id, self.emit,
            resume_fn=lambda cid: self.events.append(("resume", cid)),
            run_id=run_id)

    def resumes(self):
        return [e for e in self.events if e[0] == "resume"]

    def tool_results(self):
        return [m for m in self.store.list_messages(self.chat_id)
                if m.get("role") == "tool"]

    # -- the happy path ------------------------------------------------------

    def test_settled_batch_delivers_one_result_per_call_and_one_resume(self):
        run_a = self.store.create_subagent_run(
            self.chat_id, "brief A", tool_call_id="call-a", label="alpha")
        run_b = self.store.create_subagent_run(
            self.chat_id, "brief B", tool_call_id="call-b")
        self.store.add_message(self.chat_id, "assistant", "",
                               tool_calls=[
                                   _assistant_call("call-a"),
                                   _assistant_call("call-b")])
        self.finish(run_a, summary="alpha done",
                    files_touched=["a.py"], test_results="3 passed",
                    open_questions=["ship it?"])
        self.finish(run_b, summary="beta done")
        resumed = self.deliver()
        self.assertTrue(resumed)
        results = self.tool_results()
        self.assertEqual([m["tool_call_id"] for m in results],
                         ["call-a", "call-b"])
        digest_a = results[0]["content"]
        self.assertIn("alpha", digest_a)
        self.assertIn(run_a["id"], digest_a)
        self.assertIn("alpha done", digest_a)
        self.assertIn("a.py", digest_a)
        self.assertIn("3 passed", digest_a)
        self.assertIn("ship it?", digest_a)
        # The digest self-identifies: the brief anchor quotes the
        # task's first line; the waited line carries both anchors.
        self.assertIn('Brief: "brief A"', digest_a)
        self.assertIn("Waited: ", digest_a)
        self.assertIn("spawned ", digest_a)
        self.assertIn("finished ", digest_a)
        # ONE resume for the batch (not one per run) ...
        self.assertEqual(len(self.resumes()), 1)
        self.assertEqual(self.resumes()[0][1], self.chat_id)
        # ... and exactly one subagent_resumed event.
        resumed_events = [e for e in self.events if e[1] == "subagent_resumed"]
        self.assertEqual(len(resumed_events), 1)
        self.assertEqual(resumed_events[0][2], {"chatId": self.chat_id})
        # Every result publishes a client-visible ``message`` event.
        message_events = [e for e in self.events if e[1] == "message"]
        self.assertEqual(len(message_events), 2)
        self.assertEqual(message_events[0][2]["tool_call_id"], "call-a")

    def test_running_batch_is_a_noop_until_the_last_run_finishes(self):
        run_a = self.store.create_subagent_run(
            self.chat_id, "brief A", tool_call_id="call-a")
        run_b = self.store.create_subagent_run(
            self.chat_id, "brief B", tool_call_id="call-b")
        self.store.add_message(self.chat_id, "assistant", "",
                               tool_calls=[_assistant_call("call-a"),
                                           _assistant_call("call-b")])
        self.finish(run_a)
        # One run still running: nothing delivers, nothing resumes.
        self.assertFalse(self.deliver())
        self.assertEqual(self.tool_results(), [])
        self.assertEqual(self.events, [])
        self.finish(run_b)
        self.assertTrue(self.deliver())
        self.assertEqual([m["tool_call_id"] for m in self.tool_results()],
                         ["call-a", "call-b"])
        self.assertEqual(len(self.resumes()), 1)

    def test_delivery_is_idempotent(self):
        """A second pass after the results landed delivers nothing."""
        run = self.store.create_subagent_run(
            self.chat_id, "brief", tool_call_id="call-a")
        self.store.add_message(self.chat_id, "assistant", "",
                               tool_calls=[_assistant_call("call-a")])
        self.finish(run)
        self.assertTrue(self.deliver())
        self.assertFalse(self.deliver())
        self.assertEqual(len(self.tool_results()), 1)
        self.assertEqual(len(self.resumes()), 1)

    # -- degradation paths ----------------------------------------------------

    def test_unmatched_dangling_call_gets_no_result(self):
        """A dangling subagent call with no run (spawn failed) is skipped."""
        self.store.add_message(self.chat_id, "assistant", "",
                               tool_calls=[_assistant_call("call-x"),
                                           _assistant_call("call-y")])
        run = self.store.create_subagent_run(
            self.chat_id, "brief", tool_call_id="call-x")
        self.finish(run)
        self.assertTrue(self.deliver())
        results = self.tool_results()
        self.assertEqual([m["tool_call_id"] for m in results], ["call-x"])
        self.assertEqual(len(self.resumes()), 1)

    def test_already_answered_call_gets_no_second_result(self):
        """The run's call was answered before: no duplicate delivery."""
        run = self.store.create_subagent_run(
            self.chat_id, "brief", tool_call_id="call-a")
        # The call is already answered by a tool result in history.
        self.store.add_message(self.chat_id, "assistant", "",
                               tool_calls=[_assistant_call("call-a")])
        self.store.add_message(self.chat_id, "tool", "earlier result",
                               tool_call_id="call-a")
        self.finish(run)
        self.assertFalse(self.deliver())
        # Only the pre-existing result remains: no second delivery.
        stored = [m for m in self.store.list_messages(self.chat_id)
                  if m.get("role") == "tool"]
        self.assertEqual([m["content"] for m in stored],
                         ["earlier result"])
        self.assertEqual(self.resumes(), [])

    def test_unfinished_run_digest_omits_the_waited_line(self):
        """A run with no finish stamp never fabricates an end anchor."""
        run = self.store.create_subagent_run(
            self.chat_id, "brief", tool_call_id="call-a")
        self.store.add_message(self.chat_id, "assistant", "",
                               tool_calls=[_assistant_call("call-a")])
        # The record's ``finished`` is NULL until a terminal write.
        self.assertIsNone(run["finished"])
        self.store.update_subagent_run_status(
            run["id"], "cancelled")  # terminal status, no finish stamp
        self.assertTrue(self.deliver())
        digest = self.tool_results()[0]["content"]
        self.assertNotIn("Waited:", digest)
        # The brief anchor still identifies the task.
        self.assertIn('Brief: "brief"', digest)

    def test_vanished_chat_is_a_quiet_noop(self):
        self.store.delete_chat(self.chat_id)
        self.assertFalse(deliver_if_batch_settled(
            self.store, self.chat_id, self.emit,
            resume_fn=lambda cid: None))

    def test_stray_older_running_run_does_not_delay_the_batch(self):
        # Regression: the settle check used to be chat-wide — any run
        # of the chat left ``running`` held the resume. Settlement is
        # per-batch now: a stray run of an OLDER, unrelated assistant
        # message never delays the candidate batch's delivery or its
        # one resume (the hook's own batch settles on its own).
        stray = self.store.create_subagent_run(
            self.chat_id, "old stray brief", tool_call_id="call-stray")
        self.store.add_message(self.chat_id, "assistant", "",
                               tool_calls=[_assistant_call("call-stray")])
        # The stray stays running (its batch is genuinely open).
        run = self.store.create_subagent_run(
            self.chat_id, "brief", tool_call_id="call-a")
        self.store.add_message(self.chat_id, "assistant", "",
                               tool_calls=[_assistant_call("call-a")])
        self.finish(run)
        self.assertTrue(self.deliver(run_id=run["id"]))
        self.assertEqual([m["tool_call_id"] for m in self.tool_results()],
                         ["call-a"])
        self.assertEqual(len(self.resumes()), 1)
        self.assertEqual(self.resumes()[0][1], self.chat_id)
        # The stray's call is untouched: its batch is still open.
        self.assertEqual(self.store.get_subagent_run(stray["id"])["status"],
                         "running")

    def test_watch_sibling_holds_the_resume_until_it_delivers(self):
        # A batch that announced a subagent call AND a goal_watch call
        # in one assistant message: the subagent delivery appends its
        # digest but must NOT resume (the watch sibling is dangling).
        # The settle check runs over the whole batch; the watch
        # delivery (or the cancel path) runs the same check and starts
        # the one resume.
        run = self.store.create_subagent_run(
            self.chat_id, "brief", tool_call_id="call-sub")
        self.store.add_message(self.chat_id, "assistant", "",
                               tool_calls=[_assistant_call("call-sub"),
                                           _assistant_call("call-watch",
                                                           "goal_watch")])
        self.finish(run)
        self.assertFalse(self.deliver())
        # The digest landed, attributed to the subagent call.
        self.assertEqual([m["tool_call_id"] for m in self.tool_results()],
                         ["call-sub"])
        # No resume, no resumed banner: the watch sibling holds it.
        self.assertEqual(self.resumes(), [])
        self.assertEqual([e for e in self.events
                          if e[1] == "subagent_resumed"], [])

    def test_resume_failure_is_swallowed_and_logged(self):
        """A busy chat never wedges the batch: resume errors are logged."""
        run = self.store.create_subagent_run(
            self.chat_id, "brief", tool_call_id="call-a")
        self.store.add_message(self.chat_id, "assistant", "",
                               tool_calls=[_assistant_call("call-a")])
        self.finish(run)

        def busy(cid):
            raise RuntimeError("TurnBusyError")

        self.assertTrue(deliver_if_batch_settled(
            self.store, self.chat_id, self.emit, resume_fn=busy))
        # The result is stored even though the resume failed.
        self.assertEqual(len(self.tool_results()), 1)


if __name__ == "__main__":
    unittest.main()

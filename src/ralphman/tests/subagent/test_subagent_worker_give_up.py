#!/usr/bin/env python3
"""Give-up delivery tests for :mod:`ralphman.subagent.worker`.

Covers the bounded give-up contract: a job the worker keeps failing
is retried up to ``MAX_FAILURES`` and then dead-lettered by the
consumer loop — and on THAT pass the worker drives the run to
terminal ``failed`` (the error names the give-up reason) and fires
the delivery hook, so the parent chat is never left parked on a run
that will never execute. The end-to-end path (the hook through the
real :func:`ralphman.subagent.parking.deliver_if_batch_settled` into
a parked chat's tool result + ONE resume) runs here too, with the
store being the shared in-memory harness.

Also pinned: a run the store already drove terminal before the
dead-letter is NOT re-written or re-fired (delivered exactly once),
and a mid-retry raise does not dead-letter early.

Run with:  python -m unittest ralphman.tests.subagent.test_subagent_worker_give_up -v
"""

import os
import shutil
import sys
import tempfile
import unittest

# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401

from ralphman import migrations  # noqa: F401

from ralphman.migrations import chat_migrations  # (registers the schemas)

from ralphman.shared import network_guard


def setUpModule():
    """Install the fail-fast network guard (AGENTS.md requirement)."""
    network_guard.setUpModule()


def tearDownModule():
    """Restore the real ``socket.create_connection``."""
    network_guard.tearDownModule()

from ralphman.tests.subagent_worker_helpers import (
    CONSUMER_NAME,
    SubagentWorkerFixtureMixin,
)

from ralphman.consumers import MAX_FAILURES
from ralphman.subagent.parking import deliver_if_batch_settled


class SubagentWorkerGiveUpTest(SubagentWorkerFixtureMixin, unittest.TestCase):
    """The dead-lettering pass gives the abandoned job up explicitly."""

    def setUp(self):
        super().setUp()
        self.events = []

    def _poison_worker(self, hook=None):
        """A worker whose every job raises ``always down``."""
        def run_fn(job):
            raise RuntimeError("always down")
        return self.worker(run_fn, on_run_finished=hook)

    def _drain(self, worker, passes):
        for _ in range(passes):
            worker.consume_once()

    # -- the give-up contract --------------------------------------------------

    def test_dead_lettered_run_fails_with_reason_and_fires_hook(self):
        """The bound-th pass dead-letters the row, drives the run to
        ``failed`` (the error names the give-up), and fires the
        delivery hook — exactly once."""
        run = self.new_run()
        self.publish(run["id"])
        finished = []
        worker = self._poison_worker(finished.append)
        self._drain(worker, MAX_FAILURES - 1)
        # Mid-retry: the run stays ``running`` (the budget is not spent).
        self.assertEqual(self.store.get_subagent_run(run["id"])["status"],
                         "running")
        self.assertEqual(worker.consume_once(), 1)  # the bound-th pass
        parked = self.log.dead_letters(CONSUMER_NAME)
        self.assertEqual(len(parked), 1)
        record = self.store.get_subagent_run(run["id"])
        self.assertEqual(record["status"], "failed")
        self.assertIn("gave up", record["error"])
        # One fire per raising pass PLUS the give-up's own fire: the
        # terminal write and the delivery fire are one atomic give-up
        # step (the give-up must not depend on the raising pass's
        # fire having happened to run first).
        self.assertEqual(finished, [run["id"]] * (MAX_FAILURES + 1))

    def test_mid_retry_raise_never_gives_up_early(self):
        """Below the bound the run is untouched: ``running``, no give-up
        hook fire beyond the raising pass's own no-op fire."""
        run = self.new_run()
        self.publish(run["id"])
        finished = []
        worker = self._poison_worker(finished.append)
        self._drain(worker, MAX_FAILURES - 1)
        record = self.store.get_subagent_run(run["id"])
        self.assertEqual(record["status"], "running")
        self.assertIsNone(record["error"])
        self.assertEqual(len(self.log.dead_letters()), 0)
        # The raising passes fire the hook (unchanged behaviour), but
        # the give-up path adds no extra fire before the bound.
        self.assertEqual(len(finished), MAX_FAILURES - 1)

    def test_give_up_skips_a_run_already_terminal(self):
        """A partial execution that persisted a terminal status before
        raising keeps its own status; the give-up path neither
        re-writes nor re-fires (the raising pass's hook covered it)."""
        run = self.new_run()
        self.publish(run["id"])
        finished = []

        def run_fn(job):
            self.store.finish_subagent_run(run["id"], "cancelled")
            raise RuntimeError("raised after the terminal write")

        worker = self.worker(run_fn, on_run_finished=finished.append)
        # Only the first pass executes: it persists the terminal status
        # and raises; every later pass sees a non-``running`` run and
        # acks the replay without executing (the hook fires per EXECUTED
        # pass only, so the bound is never reached and the dead-letter
        # hook never fires — the terminal status stands un-overwritten).
        self._drain(worker, 3)
        record = self.store.get_subagent_run(run["id"])
        self.assertEqual(record["status"], "cancelled")
        self.assertIsNone(record["error"])
        # One fire per EXECUTED pass (only the first executes; the
        # rest are replays); the dead-letter hook never fires — the
        # run is terminal and the status is never overwritten.
        self.assertEqual(finished, [run["id"]])
        self.assertEqual(len(self.log.dead_letters()), 0)

    def test_give_up_direct_call_on_terminal_run_is_a_noop(self):
        """The defensive branch: a give-up on a run ALREADY terminal
        (a late dead-letter hook after a concurrent terminal write)
        neither re-writes nor fires — delivery stays idempotent."""
        run = self.new_run()
        self.store.finish_subagent_run(run["id"], "complete",
                                       report={"summary": "done"})
        finished = []
        worker = self._poison_worker(finished.append)
        worker._give_up_run(run["id"], MAX_FAILURES)
        record = self.store.get_subagent_run(run["id"])
        self.assertEqual(record["status"], "complete")
        self.assertIsNone(record["error"])
        self.assertEqual(finished, [])

    def test_give_up_tolerates_a_vanished_run(self):
        """A run gone by give-up time (deleted between attempts — the
        handler's own KeyError path acks vanished runs, so reaching
        here means it vanished after the last raise): quiet no-op, no
        hook fire, no crash. The row's fate is the loop's, untouched."""
        finished = []
        worker = self._poison_worker(finished.append)
        worker._give_up_run("run-that-never-was", MAX_FAILURES)
        self.assertEqual(finished, [])
        self.assertEqual(len(self.log.dead_letters()), 0)

    # -- the end-to-end delivery through the real parking machinery ------------

    def test_parked_parent_chat_receives_the_failure_tool_result(self):
        """The whole lane: a dead-lettered job delivers an explicit
        failure tool result to the parked parent chat and resumes it
        ONCE — through the hook the worker fires and the real
        ``deliver_if_batch_settled`` (the store boundary is the shared
        in-memory harness; no chat engine, no network)."""
        run = self.new_run("Do the thing.", tool_call_id="call-giveup")
        self.store.add_message(self.chat_id, "assistant", "", tool_calls=[
            {"id": "call-giveup",
             "function": {"name": "subagent", "arguments": "{}"}}])
        self.publish(run["id"])

        def deliver(run_id):
            deliver_if_batch_settled(
                self.store, self.chat_id, self._emit,
                resume_fn=lambda cid: self.events.append(("resume", cid)),
                run_id=run_id)

        worker = self._poison_worker(deliver)
        self._drain(worker, MAX_FAILURES)
        record = self.store.get_subagent_run(run["id"])
        self.assertEqual(record["status"], "failed")
        # The parked call is answered with the failure digest.
        results = [m for m in self.store.list_messages(self.chat_id)
                   if m.get("role") == "tool"]
        self.assertEqual([m["tool_call_id"] for m in results],
                         ["call-giveup"])
        digest = results[0]["content"]
        self.assertIn("status 'failed'", digest)  # the terminal status
        self.assertIn(record["error"], digest)  # the give-up reason
        self.assertIn("Subagent run", digest)
        # Exactly one resume of the parked chat.
        self.assertEqual([e for e in self.events if e[0] == "resume"],
                         [("resume", self.chat_id)])

    def _emit(self, chat_id, event, payload):
        self.events.append((chat_id, event, payload))


if __name__ == "__main__":
    unittest.main()

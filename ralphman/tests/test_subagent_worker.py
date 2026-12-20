#!/usr/bin/env python3
"""Worker tests for :mod:`ralphman.subagent.worker`.

Covers (goal contract, fake run function only — no network, no real
data dir):

* jobs execute SEQUENTIALLY within one pass, in publish order;
* a raising job does not wedge the worker: the cursor does not
  advance, the row is retried, and later jobs still run; past
  ``MAX_FAILURES`` the row is dead-lettered and acked past;
* a replayed job for a finished run is acked ``ignored`` (the run
  record is the idempotency guard — never a second execution);
* a malformed row (contract violation) is acked ``ignored`` without
  touching the run function;
* a job for a vanished run/chat is acked once, terminal, no retry;
* an empty queue acks nothing.

The thread is never started: ``consume_once`` is the synchronous test
entry point (the exact pattern of ``test_consumer_ack_contract.py``).

Run with:  python ralphman/tests/test_subagent_worker.py
"""

import os
import shutil
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, ".."))
sys.path.insert(0, os.path.join(_HERE, "..", "migrations"))

try:
    from ralphman import migrations  # noqa: F401
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import migrations  # noqa: F401

import chat_migrations  # noqa: F401,E402  (registers the schemas)
from chats_helpers import ChatTemplateMixin  # noqa: E402

from shared import network_guard  # noqa: E402


def setUpModule():
    """Install the fail-fast network guard (AGENTS.md requirement)."""
    network_guard.setUpModule()


def tearDownModule():
    """Restore the real ``socket.create_connection``."""
    network_guard.tearDownModule()

from ralphman import consumer_loop, events_log  # noqa: E402
from ralphman.consumer_loop import MAX_FAILURES  # noqa: E402
from ralphman.migrations import board_migrations  # noqa: E402,F401
from ralphman.subagent.queue import publish_subagent_job  # noqa: E402
from ralphman.subagent.worker import (  # noqa: E402
    CONSUMER_NAME,
    SubagentWorker,
)

TOPIC = events_log.SUBAGENT_JOB_TOPIC


class SubagentWorkerTest(ChatTemplateMixin, unittest.TestCase):
    """The sequential consumer over the durable ``subagent.job`` topic."""

    def setUp(self):
        super().setUp()
        # The chat store (run records) and the durable log (the queue)
        # live in separate throwaway files — the log rides the board
        # schema's ``events_log`` tables.
        self.board_path = os.path.join(self.tmpdir, "board.db")
        conn = migrations.connect(self.board_path, journal_mode="OFF")
        try:
            board_migrations.BOARD_SCHEMA.migrate(conn)
        finally:
            conn.close()
        self.log = events_log.EventLog(self.board_path,
                                       journal_mode="OFF")
        self.chat_id = self.store.create_chat("Parent")["id"]
        # Isolate the module-level failure budget (consumer_loop).
        consumer_loop._failures.clear()
        self.jobs = []

    def tearDown(self):
        consumer_loop._failures.clear()
        super().tearDown()

    # -- helpers -------------------------------------------------------------

    def new_run(self, brief="Do the thing."):
        return self.store.create_subagent_run(self.chat_id, brief)

    def publish(self, run_id):
        return publish_subagent_job(self.log, run_id)

    def worker(self, run_fn=None):
        def tracking(run):
            self.jobs.append(run["id"])
            if run_fn is not None:
                run_fn(run)

        return SubagentWorker(self.store, event_log=self.log,
                              run_fn=tracking)

    # -- the sequential contract ----------------------------------------------

    def test_jobs_execute_sequentially_in_publish_order(self):
        first = self.new_run("first")
        second = self.new_run("second")
        self.publish(first["id"])
        self.publish(second["id"])
        worker = self.worker()
        self.assertEqual(worker.consume_once(), 2)
        self.assertEqual(self.jobs, [first["id"], second["id"]])
        self.assertEqual(self.log.get_cursor(CONSUMER_NAME), 2)
        # Nothing left to read.
        self.assertEqual(worker.consume_once(), 0)

    def test_empty_queue_acks_nothing(self):
        worker = self.worker()
        self.assertEqual(worker.consume_once(), 0)
        self.assertEqual(self.jobs, [])
        self.assertEqual(self.log.get_cursor(CONSUMER_NAME), 0)

    # -- the failure path -------------------------------------------------------

    def test_raising_job_does_not_wedge_the_worker(self):
        """A raising job leaves the cursor in place and the next pass
        still runs the following job: a failed job never wedges the
        worker (the consumer_loop contract)."""
        boom = self.new_run("boom")
        good = self.new_run("good")
        self.publish(boom["id"])
        self.publish(good["id"])

        attempts = []

        def run_fn(run):
            attempts.append(run["id"])
            if run["id"] == boom["id"]:
                raise RuntimeError("job crashed")

        worker = self.worker(run_fn)
        # The pass runs both rows: the raising one fails (not acked),
        # the healthy one runs and is acked past it.
        self.assertEqual(worker.consume_once(), 1)
        self.assertEqual(attempts, [boom["id"], good["id"]])
        self.assertEqual(self.log.get_cursor(CONSUMER_NAME), 2)

    def test_poison_row_is_retried_then_dead_lettered(self):
        """The full bound: a job that keeps raising is retried up to
        ``MAX_FAILURES``, then parked in the dead-letter store and
        acked past."""
        run = self.new_run()
        self.publish(run["id"])

        def run_fn(job):
            raise RuntimeError("always down")

        worker = self.worker(run_fn)
        # Passes 1..MAX_FAILURES-1: retried, cursor stays put.
        for _ in range(MAX_FAILURES - 1):
            self.assertEqual(worker.consume_once(), 0)
            self.assertEqual(self.log.get_cursor(CONSUMER_NAME), 0)
        # The bound-th pass: dead-lettered and acked past.
        self.assertEqual(worker.consume_once(), 1)
        self.assertEqual(self.log.get_cursor(CONSUMER_NAME), 1)
        parked = self.log.dead_letters(CONSUMER_NAME)
        self.assertEqual(len(parked), 1)
        self.assertEqual(parked[0]["seq"], 1)
        self.assertEqual(parked[0]["channel"], TOPIC)
        # Exactly one parked row in the whole log.
        self.assertEqual(len(self.log.dead_letters()), 1)

    # -- the idempotency and contract paths -------------------------------------

    def test_finished_run_replay_is_ignored(self):
        """A replayed row for a run that is no longer ``running`` is
        acked ``ignored`` — the run record is the state, so a replay
        never executes the brief a second time."""
        run = self.new_run()
        self.publish(run["id"])
        self.publish(run["id"])  # a replay, queued before either runs
        self.store.update_subagent_run_status(
            run["id"], "complete", finished=True)
        worker = self.worker()
        self.assertEqual(worker.consume_once(), 2)
        self.assertEqual(self.jobs, [])  # never executed
        self.assertEqual(self.log.get_cursor(CONSUMER_NAME), 2)

    def test_malformed_row_is_ignored(self):
        """A row violating the message contract is never this worker's
        work: acked ``ignored``, the run function never called."""
        self.log.publish(TOPIC, TOPIC, {"nope": True}, bus=None)
        worker = self.worker()
        self.assertEqual(worker.consume_once(), 1)
        self.assertEqual(self.jobs, [])
        self.assertEqual(self.log.get_cursor(CONSUMER_NAME), 1)

    def test_vanished_run_is_acked_once_without_retry(self):
        """A run deleted before the job ran is terminal: acked once,
        no retry burn, no dead letter."""
        self.publish("gone-" + "x" * 8)
        worker = self.worker()
        self.assertEqual(worker.consume_once(), 1)
        self.assertEqual(self.jobs, [])
        self.assertEqual(self.log.get_cursor(CONSUMER_NAME), 1)
        self.assertEqual(self.log.dead_letters(), [])


if __name__ == "__main__":
    unittest.main()

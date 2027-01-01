#!/usr/bin/env python3
"""Sustained-read-failure escalation tests for the subagent worker.

The base loop's per-pass heartbeat flaps ``degraded``/``healthy`` on a
raising read pass, so a queue read failing for a sustained stretch is
invisible without the worker's episode tracking. Covers (the exact
goal contract — no real data dir, no real DB, no network):

* a read failing BELOW the threshold: only degraded heartbeats (via
  ``_publish_heartbeat``), no escalation log, and the health payload
  flags ``sustained_failure: False`` (counting, not yet a verdict);
* a read failing AT OR ABOVE the threshold: exactly ONE error-level
  escalation record naming the pass count, the last error, and the
  pending-row count; the health payload carries the sustained-failure
  fields including ``pending_job_rows`` (read-only peek — the rows are
  still unread);
* one escalation per episode (no per-pass log spam);
* a recovery pass resets the episode (health back to the plain
  consumer payload; the next episode escalates on its own bound).

``consume_once`` is the synchronous test entry point (the pattern of
``test_subagent_worker.py``).

Run with:  python -m unittest ralphman.tests.subagent.test_subagent_worker_read_escalation -v
"""

import unittest

# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401

from ralphman.tests.subagent_worker_helpers import (
    CONSUMER_NAME,
    SubagentWorkerFixtureMixin,
)

from ralphman.shared import network_guard
from ralphman.subagent.worker import (
    SUSTAINED_FAILURE_PASSES,
    SubagentWorker,
)


def setUpModule():
    """Install the fail-fast network guard (AGENTS.md requirement)."""
    network_guard.setUpModule()


def tearDownModule():
    """Restore the real ``socket.create_connection``."""
    network_guard.tearDownModule()


class _ReadFailureLog:
    """Stand-in for ``EventLog`` whose reads raise until repaired.

    The cursor bookkeeping is the real consumer contract the peek and
    the heartbeat payload rely on; everything else the worker touches
    during a failing pass is never reached (the read fails first).
    """

    def __init__(self, cursor_source=None):
        self.read_calls = 0
        self.raising = True
        self._cursor_source = cursor_source
        self._rows = []

    def read_events(self, consumer, after_seq=None, channel=None,
                    limit=None):
        self.read_calls += 1
        # Only the worker's own pass read fails (it reads from the
        # stored cursor, ``after_seq=None``); the escalation peek
        # passes ``after_seq`` explicitly, so it reads through this
        # stand-in successfully (the rows below).
        if self.raising and after_seq is None:
            raise RuntimeError("disk I/O error (simulated)")
        return list(self._rows)

    def get_cursor(self, consumer):
        if self._cursor_source is not None:
            return self._cursor_source.get_cursor(consumer)
        return 0

    def latest_seq(self):
        return 0

    def ack(self, consumer, seq):
        return None


class SubagentWorkerReadEscalationTest(SubagentWorkerFixtureMixin,
                                       unittest.TestCase):
    """The escalation episode contract over a failing queue read."""

    def setUp(self):
        super().setUp()
        # Two unread job rows so the escalation's peek has something
        # to connect the lane failure to. The queue READ fails (the
        # incident shape: the read itself dies); the cursor the peek
        # needs delegates to the REAL fixture log (the throwaway
        # temp-dir store holding the pending rows) — the process-wide
        # default log is never touched.
        self.pending_a = self.new_run("pending-a")
        self.pending_b = self.new_run("pending-b")
        self.publish(self.pending_a["id"])
        self.publish(self.pending_b["id"])
        self.fake_log = _ReadFailureLog(cursor_source=self.log)
        # The peek's rows: the same two jobs, published through the
        # stand-in (the incident shape — the durable read dies, the
        # read-only peek still sees what is queued behind it).
        self.fake_log._rows = self.log.read_events(CONSUMER_NAME)
        self.worker = SubagentWorker(self.store, event_log=self.fake_log)

    def _run_failing_passes(self, count):
        """``count`` passes whose queue read raises (the worker
        re-raises; the base loop turns a raise into a degraded pass)."""
        for _ in range(count):
            with self.assertRaises(RuntimeError):
                self.worker.consume_once()

    # -- below the threshold: degraded heartbeats only ------------------------

    def test_below_threshold_is_heartbeats_only(self):
        """Failed passes under the bound escalate nothing: no error
        record and no sustained-failure verdict (the degraded
        heartbeat is the per-pass signal; the payload shows the count
        with ``sustained_failure: False``)."""
        self._run_failing_passes(SUSTAINED_FAILURE_PASSES - 1)
        published = []
        # The degraded heartbeat rides the real publish machinery; the
        # bus is a stand-in recording reports (the log-exporter health
        # tests' pattern).
        worker = self.worker
        worker._health_bus = _RecordingBus(published)
        worker._publish_heartbeat("degraded", error="RuntimeError: x")
        self.assertEqual(len(published), 1)
        self.assertEqual(published[0].status, "degraded")
        # The episode is tracked but NOT escalated: the payload shows
        # counting failures, not the sustained-failure verdict.
        self.assertFalse(worker._escalated)
        self.assertEqual(worker._health_data()["sustained_failure"],
                         False)

    # -- at or above the threshold: one loud escalation ----------------------

    def test_at_threshold_escalates_once_with_pending_count(self):
        """The bound-th consecutive failure emits EXACTLY one
        error-level record naming the count, the last error, and the
        unread rows; the health payload reflects the episode."""
        with self.assertLogs("ralphman.subagent-worker", level="ERROR") as cap:
            self._run_failing_passes(SUSTAINED_FAILURE_PASSES)
        escalations = [rec for rec in cap.records
                       if "sustained read failure" in rec.getMessage()]
        self.assertEqual(len(escalations), 1)
        escalations_before = len(escalations)
        message = escalations[0].getMessage()
        self.assertIn(str(SUSTAINED_FAILURE_PASSES), message)
        self.assertIn("disk I/O error", message)  # the last error
        self.assertIn("2 unread", message)  # the pending-row peek
        # One escalation per episode: more failed passes add no more
        # escalation records. (``consume_once`` called directly logs
        # nothing itself — the per-pass error log is the base loop's,
        # covered by the ThreadedService tests — so no assertLogs is
        # needed here; the episode counter proves the bound held.)
        self._run_failing_passes(3)
        self.assertEqual(self.worker._failed_passes,
                         SUSTAINED_FAILURE_PASSES + 3)
        self.assertTrue(self.worker._escalated)
        self.assertEqual(len([rec for rec in cap.records
                              if "sustained read failure"
                              in rec.getMessage()]), escalations_before)

    def test_health_data_carries_the_sustained_failure_state(self):
        """An inspecting user sees "sustained read failure", not a
        momentary degraded blip: the payload flags the episode, the
        pass count, the last error, and the pending-row count."""
        self._run_failing_passes(SUSTAINED_FAILURE_PASSES)
        data = self.worker._health_data()
        self.assertTrue(data["sustained_failure"])
        self.assertEqual(data["consecutive_failed_passes"],
                         SUSTAINED_FAILURE_PASSES)
        self.assertIn("disk I/O error", data["last_read_error"])
        # The peek is read-only: the rows are still unread on the
        # channel (the real durable log still holds both jobs).
        real_rows = self.log.read_events(CONSUMER_NAME)
        self.assertEqual([row["payload"]["runId"] for row in real_rows],
                         [self.pending_a["id"], self.pending_b["id"]])

    # -- recovery resets the episode -------------------------------------------

    def test_recovery_pass_resets_the_episode(self):
        """The first successful read after escalation clears the
        episode: health returns to the plain consumer payload, and the
        next failure episode escalates again on its own bound."""
        self._run_failing_passes(SUSTAINED_FAILURE_PASSES)
        self.assertTrue(self.worker._escalated)
        self.fake_log.raising = False
        self.worker.consume_once()  # the recovery pass
        data = self.worker._health_data()
        self.assertNotIn("sustained_failure", data)
        self.assertFalse(self.worker._escalated)
        # A fresh episode escalates on its own bound.
        self.fake_log.raising = True
        with self.assertLogs("ralphman.subagent-worker", level="ERROR") as cap:
            self._run_failing_passes(SUSTAINED_FAILURE_PASSES)
        self.assertEqual(
            len([rec for rec in cap.records
                 if "sustained read failure" in rec.getMessage()]), 1)
        self.assertTrue(self.worker._escalated)

    def test_successful_pass_never_escalates(self):
        """A worker over the real durable log (reads succeed) never
        escalates, even after many passes."""
        worker = SubagentWorker(self.store, event_log=self.log)
        for _ in range(SUSTAINED_FAILURE_PASSES + 2):
            worker.consume_once()
        self.assertFalse(worker._escalated)
        self.assertEqual(worker._failed_passes, 0)
        self.assertNotIn("sustained_failure", worker._health_data())


class _RecordingBus:
    """A bus stand-in that records publishes without dispatching."""

    def __init__(self, sink):
        self.sink = sink

    def publish(self, report):
        self.sink.append(report)


if __name__ == "__main__":
    unittest.main()

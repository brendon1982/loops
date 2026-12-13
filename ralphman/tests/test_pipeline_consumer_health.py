#!/usr/bin/env python3
"""Tests for the pipeline consumer's health publishing.

Covers:

* **Heartbeat on a work pass** — the consumer publishes a ``healthy``
  report with the expected data keys (cursor, latest_seq, lag,
  last_feature_id, last_processed_seq, jobs_acked, current_feature_id,
  current_run_id) after each pass.
* **Degraded on a raising pass** — a work pass that raises publishes
  ``degraded`` with the error detail; the loop keeps going.
* **Best-effort publishing** — a broken bus never breaks the pass.

The shared loop's cadence (publish after every pass, silence is
detectable) is covered by the chat consumer's health tests; this module
covers the pipeline consumer's payload hook and wiring only.

Run with:  python -m unittest ralphman.tests.test_pipeline_consumer_health -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

sys_path_hack = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.join(sys_path_hack, "migrations"))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import events_log  # noqa: E402

from ralphman import migrations  # noqa: E402
from ralphman.migrations import board_migrations  # noqa: E402,F401
import pipeline_consumer  # noqa: E402
from ralphman.health.report import (  # noqa: E402
    STATUS_DEGRADED,
    STATUS_HEALTHY,
)


class _RecordingBus:
    """A bus stand-in that records publishes without dispatching."""

    def __init__(self):
        self.reports = []

    def publish(self, report):
        self.reports.append(report)


class _Coordinator:
    """Minimal coordinator stand-in: records run calls, tracks the run.

    ``current_feature_id`` mirrors the real coordinator's property;
    ``_current_run_id`` mirrors the private attribute the heartbeat
    reads for triage.
    """

    def __init__(self):
        self.ran = []
        self.current_feature_id = None
        self._current_run_id = None

    def run_pipeline(self, feature_id):
        self.ran.append(feature_id)
        # The real coordinator clears the tracking fields when the run
        # finishes; mirror that so the post-pass payload is accurate.
        self.current_feature_id = None
        self._current_run_id = None


class PipelineConsumerHeartbeatTests(unittest.TestCase):
    """The consumer publishes a heartbeat with the expected data."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-health-pc-")
        self.db_path = os.path.join(self.tmpdir, "board.db")
        conn = migrations.connect(self.db_path, journal_mode="OFF")
        try:
            board_migrations.BOARD_SCHEMA.migrate(conn)
        finally:
            conn.close()
        self.log = events_log.EventLog(self.db_path, journal_mode="OFF")
        self.bus = _RecordingBus()

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _consumer(self, coordinator=None, run_fn=None):
        return pipeline_consumer.PipelineConsumer(
            coordinator, event_log=self.log, run_fn=run_fn,
            health_bus=self.bus)

    def _publish_job(self, feature_id):
        self.log.publish(events_log.FEATURE_REVIEWABLE_TOPIC,
                         events_log.FEATURE_REVIEWABLE_TOPIC,
                         events_log.contract.make_feature_reviewable(
                             feature_id, "card-1"),
                         bus=None)

    def test_heartbeat_on_a_work_pass_carries_the_expected_keys(self):
        self._publish_job("f1")
        coordinator = _Coordinator()
        consumer = self._consumer(coordinator=coordinator)
        consumer._work_once()
        # The heartbeat is published by the shared loop after each
        # pass; drive the loop's publish path for this one pass.
        consumer._publish_heartbeat("healthy")
        self.assertEqual(len(self.bus.reports), 1)
        report = self.bus.reports[0]
        self.assertEqual(report.subsystem, "pipeline-consumer")
        self.assertEqual(report.status, STATUS_HEALTHY)
        data = report.data
        self.assertEqual(data["cursor"], 1)
        self.assertEqual(data["latest_seq"], 1)
        self.assertEqual(data["lag"], 0)
        self.assertEqual(data["last_feature_id"], "f1")
        self.assertEqual(data["last_processed_seq"], 1)
        self.assertEqual(data["jobs_acked"], 1)
        # No run in flight after the pass finished.
        self.assertIsNone(data["current_feature_id"])
        self.assertIsNone(data["current_run_id"])
        self.assertEqual(coordinator.ran, ["f1"])

    def test_heartbeat_surfaces_an_in_flight_run(self):
        self._publish_job("f1")
        coordinator = _Coordinator()

        def run_fn(feature_id):
            # Simulate the coordinator tracking the in-flight run.
            coordinator.current_feature_id = feature_id
            coordinator._current_run_id = 42

        consumer = self._consumer(coordinator=coordinator, run_fn=run_fn)
        consumer._work_once()
        # The run finished but the fake left the tracking fields set:
        # the payload must surface them verbatim.
        consumer._publish_heartbeat("healthy")
        data = self.bus.reports[0].data
        self.assertEqual(data["current_feature_id"], "f1")
        self.assertEqual(data["current_run_id"], 42)

    def test_heartbeat_on_an_empty_pass(self):
        consumer = self._consumer()
        consumer._work_once()
        consumer._publish_heartbeat("healthy")
        self.assertEqual(len(self.bus.reports), 1)
        report = self.bus.reports[0]
        self.assertEqual(report.status, STATUS_HEALTHY)
        self.assertEqual(report.data["cursor"], 0)
        self.assertEqual(report.data["latest_seq"], 0)
        self.assertEqual(report.data["lag"], 0)
        self.assertEqual(report.data["jobs_acked"], 0)
        self.assertIsNone(report.data["last_feature_id"])
        self.assertIsNone(report.data["last_processed_seq"])
        self.assertIsNone(report.data["current_feature_id"])
        self.assertIsNone(report.data["current_run_id"])

    def test_lag_reflects_a_backlog(self):
        # Two jobs the consumer has not read yet.
        self._publish_job("f1")
        self._publish_job("f2")
        consumer = self._consumer(run_fn=lambda feature_id: None)
        consumer._work_once()
        consumer._publish_heartbeat("healthy")
        data = self.bus.reports[0].data
        # The pass consumed both rows, so the cursor caught up.
        self.assertEqual(data["lag"], 0)
        self.assertEqual(data["cursor"], 2)
        self.assertEqual(data["jobs_acked"], 2)

    def test_degraded_publish_carries_the_error_detail(self):
        consumer = self._consumer()
        consumer._publish_heartbeat("degraded",
                                    error="RuntimeError: queue exploded")
        self.assertEqual(len(self.bus.reports), 1)
        report = self.bus.reports[0]
        self.assertEqual(report.status, STATUS_DEGRADED)
        self.assertIn("RuntimeError", report.data["error"])
        self.assertIn("queue exploded", report.data["error"])

    def test_no_bus_means_no_publishing(self):
        consumer = self._consumer()
        consumer._health_bus = None
        self._publish_job("f1")
        consumer._work_once()
        self.assertEqual(self.bus.reports, [])

    def test_broken_bus_never_breaks_the_pass(self):
        class _BrokenBus:
            def publish(self, report):
                raise RuntimeError("bus down")

        self._publish_job("f1")
        consumer = self._consumer(run_fn=lambda feature_id: None)
        consumer._health_bus = _BrokenBus()
        # The work pass itself must succeed despite the broken bus.
        consumer._work_once()
        self.assertEqual(self.log.get_cursor(
            pipeline_consumer.CONSUMER_NAME), 1)

    def test_health_data_lookup_failure_degrades_to_none_fields(self):
        class _BrokenLog:
            def read_events(self, *args, **kwargs):
                return []

            def get_cursor(self, consumer):
                raise RuntimeError("db gone")

            def latest_seq(self):
                raise RuntimeError("db gone")

        consumer = self._consumer()
        consumer.event_log = _BrokenLog()
        data = consumer._health_data()
        self.assertIsNone(data["cursor"])
        self.assertIsNone(data["latest_seq"])
        self.assertIsNone(data["lag"])


if __name__ == "__main__":
    unittest.main()

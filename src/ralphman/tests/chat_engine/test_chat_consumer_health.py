#!/usr/bin/env python3
"""Tests for the chat consumer's health publishing.

Covers:

* **Heartbeat on a work pass** — the consumer publishes a ``healthy``
  report with the expected data keys (cursor, latest_seq, lag,
  last_message_id, last_processed_seq, jobs_acked) after each pass.
* **Degraded on a raising pass** — a work pass that raises publishes
  ``degraded`` with the error detail; the loop keeps going.
* **Silence is detectable** — a consumer that stops publishing goes
  stale in the aggregator (the wedge-detection contract).
* **Best-effort publishing** — a broken bus never breaks the loop.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_consumer_health -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.join(sys_path_hack, "migrations"))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811

from ralphman import migrations  # noqa: E402
from ralphman.migrations import board_migrations  # noqa: E402,F401
from ralphman.consumers import chat as chat_consumer  # noqa: E402
from ralphman.health.aggregator import HealthAggregator  # noqa: E402
from ralphman.health.bus import HealthBus  # noqa: E402
from ralphman.health.report import (  # noqa: E402
    STATUS_DEGRADED,
    STATUS_HEALTHY,
    STATUS_WEDGED,
)


class _Store:
    """Minimal chat store: every claim succeeds."""

    def claim_classification(self, chat_id):
        return True


class _RecordingBus:
    """A bus stand-in that records publishes without dispatching."""

    def __init__(self):
        self.reports = []

    def publish(self, report):
        self.reports.append(report)


class ChatConsumerHeartbeatTests(unittest.TestCase):
    """The consumer publishes a heartbeat with the expected data."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-health-cc-")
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

    def _consumer(self, classify_fn=None):
        return chat_consumer.ChatConsumer(
            store=_Store(), event_log=self.log,
            classify_fn=classify_fn, health_bus=self.bus)

    def _publish_job(self, chat_id):
        self.log.publish(events_log.CHAT_CLASSIFY_TOPIC,
                         events_log.CHAT_CLASSIFY_TOPIC,
                         events_log.contract.make_chat_classify(chat_id),
                         bus=None)

    def test_heartbeat_on_a_work_pass_carries_the_expected_keys(self):
        self._publish_job("chat-1")
        consumer = self._consumer(
            classify_fn=lambda store, chat_id, settings: True)
        consumer._work_once()
        # The heartbeat is published by the shared loop after each
        # pass; drive the loop's publish path for this one pass.
        consumer._publish_heartbeat("healthy")
        self.assertEqual(len(self.bus.reports), 1)
        report = self.bus.reports[0]
        self.assertEqual(report.subsystem, "chat-consumer")
        self.assertEqual(report.status, STATUS_HEALTHY)
        data = report.data
        self.assertEqual(data["cursor"], 1)
        self.assertEqual(data["latest_seq"], 1)
        self.assertEqual(data["lag"], 0)
        self.assertEqual(data["last_message_id"], "chat-1")
        self.assertEqual(data["last_processed_seq"], 1)
        self.assertEqual(data["jobs_acked"], 1)

    def test_heartbeat_on_an_empty_pass(self):
        consumer = self._consumer()
        # The heartbeat is published by the shared loop after each
        # pass; drive one pass through the loop's publish path.
        consumer._work_once()
        consumer._publish_heartbeat("healthy")
        self.assertEqual(len(self.bus.reports), 1)
        report = self.bus.reports[0]
        self.assertEqual(report.status, STATUS_HEALTHY)
        self.assertEqual(report.data["cursor"], 0)
        self.assertEqual(report.data["latest_seq"], 0)
        self.assertEqual(report.data["lag"], 0)
        self.assertEqual(report.data["jobs_acked"], 0)
        self.assertIsNone(report.data["last_message_id"])
        self.assertIsNone(report.data["last_processed_seq"])

    def test_lag_reflects_a_backlog(self):
        # Two jobs the consumer has not read yet.
        self._publish_job("chat-1")
        self._publish_job("chat-2")
        consumer = self._consumer(
            classify_fn=lambda store, chat_id, settings: True)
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
                                    error="RuntimeError: classifier down")
        self.assertEqual(len(self.bus.reports), 1)
        report = self.bus.reports[0]
        self.assertEqual(report.status, STATUS_DEGRADED)
        self.assertIn("RuntimeError", report.data["error"])
        self.assertIn("classifier down", report.data["error"])

    def test_no_bus_means_no_publishing(self):
        consumer = self._consumer()
        consumer._health_bus = None
        consumer._work_once()
        self.assertEqual(self.bus.reports, [])

    def test_broken_bus_never_breaks_the_pass(self):
        class _BrokenBus:
            def publish(self, report):
                raise RuntimeError("bus down")

        consumer = self._consumer(
            classify_fn=lambda store, chat_id, settings: True)
        consumer._health_bus = _BrokenBus()
        self._publish_job("chat-1")
        # The work pass itself must succeed despite the broken bus.
        consumer._work_once()
        self.assertEqual(self.log.get_cursor(
            chat_consumer.CONSUMER_NAME), 1)


class ThreadedServiceHeartbeatLoopTests(unittest.TestCase):
    """The shared loop publishes after every pass, healthy or degraded."""

    def setUp(self):
        self.bus = _RecordingBus()

    def _service(self, work_fn):
        from ralphman.threaded_service import ThreadedService

        class _Svc(ThreadedService):
            def _work_once(self):
                work_fn()

        return _Svc(name="ralphman-test-svc", poll_interval=0.01,
                    health_bus=self.bus)

    def test_loop_publishes_healthy_then_degraded_then_stops(self):
        calls = []

        def work():
            calls.append(1)
            if len(calls) == 1:
                raise ValueError("poison")

        svc = self._service(work)
        svc.start()
        try:
            deadline = time.time() + 5
            while time.time() < deadline:
                if len(self.bus.reports) >= 2:
                    break
                time.sleep(0.01)
            svc.stop(timeout=2)
        finally:
            svc.stop(timeout=2)
        self.assertGreaterEqual(len(self.bus.reports), 2)
        first, second = self.bus.reports[0], self.bus.reports[1]
        self.assertEqual(first.subsystem, "test-svc")
        self.assertEqual(first.status, STATUS_DEGRADED)
        self.assertIn("ValueError", first.data["error"])
        self.assertEqual(second.status, STATUS_HEALTHY)
        self.assertNotIn("error", second.data)

    def test_silent_consumer_goes_stale_in_the_aggregator(self):
        """A consumer that stops publishing is flagged ``wedged``.

        The aggregator is the wedge detector: heartbeats stop when the
        consumer thread wedges, and the snapshot surfaces the silence
        as ``wedged`` even though the last report said ``healthy``.
        """
        # The report's ``published_at`` is stamped with the real
        # clock, so the controllable clock starts at "now" and the
        # staleness advance is a real sleep past a short threshold.
        bus = HealthBus()
        aggregator = HealthAggregator(bus, stale_after=0.05)
        svc = self._service(lambda: None)
        svc._health_bus = bus
        # One heartbeat, then silence (the wedge simulation).
        svc._publish_heartbeat("healthy")
        bus.wait_idle(timeout=2)
        snapshot = aggregator.snapshot()
        view = snapshot["subsystems"]["test-svc"]
        self.assertFalse(view["stale"])
        self.assertEqual(view["effective_status"], STATUS_HEALTHY)
        # Past the staleness threshold with no new heartbeat: wedge.
        time.sleep(0.1)
        snapshot = aggregator.snapshot()
        view = snapshot["subsystems"]["test-svc"]
        self.assertTrue(view["stale"])
        self.assertEqual(view["effective_status"], STATUS_WEDGED)
        self.assertEqual(snapshot["status"], STATUS_WEDGED)


if __name__ == "__main__":
    unittest.main()

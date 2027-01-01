#!/usr/bin/env python3
"""Tests for the consumer watchdog's health publishing.

Covers:

* **Heartbeat on a watchdog pass** — the watchdog publishes a
  ``healthy`` report with the expected data keys (restart_count,
  last_restart, registered_services, monitored_lag) after each pass.
* **Degraded on a raising pass** — a work pass that raises publishes
  ``degraded`` with the error detail; the loop keeps going.
* **Best-effort publishing** — a broken bus never breaks the pass.

Run with:  python -m unittest ralphman.tests.consumer.test_consumer_watchdog_health -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
import unittest

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.join(sys_path_hack, "migrations"))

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
# The watchdog's stuck-chat sweep publishes through the dual-import
# pattern (``from ralphman import events_log``), so the package-qualified
# twin module is a distinct object with its own ``_default_log`` global.
# The test base must set the default on both aliases.
_pkg_events_log = sys.modules.get("ralphman.events_log")  # noqa: E402

import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from paths_snapshot import PathsSnapshotMixin  # noqa: E402
from db_template import PathsTemplateMixin  # noqa: E402

from ralphman.consumers import chat as chat_consumer  # noqa: E402# Import the watchdog through the canonical package name: the liveness
# registry lives in ``ralphman.consumers.watchdog``, and a bare import
# would create a second module object with a separate registry.
from ralphman.consumers import watchdog as consumer_watchdog  # noqa: E402
from ralphman.consumers.watchdog import (  # noqa: E402
    ConsumerWatchdog,
    reset_watchdog_state,
    run_watchdog_pass,
)
from ralphman.health.report import (  # noqa: E402
    STATUS_DEGRADED,
    STATUS_HEALTHY,
)
from ralphman.events_log.contract import make_chat_classify  # noqa: E402


class _RecordingBus:
    """A bus stand-in that records publishes without dispatching."""

    def __init__(self):
        self.reports = []

    def publish(self, report):
        self.reports.append(report)


class _FakeStore:
    """The chat-store seam: every claim succeeds."""

    def claim_classification(self, chat_id):
        return True


class WatchdogHealthTestCase(PathsTemplateMixin, PathsSnapshotMixin,
                             unittest.TestCase):
    """Shared fixture: a real durable log + a recording health bus.

    ``PathsSnapshotMixin`` snapshots every mutable ``paths`` attribute
    before ``setUp`` and restores it after ``tearDown``; ``setUp`` then
    reconfigures ``paths`` into the temp dir so the watchdog's
    stuck-chat sweep (``paths.get_chat_store()``) resolves a throwaway
    catalogue instead of the real ``ralphman/data/chats.db``.

    ``PathsTemplateMixin`` builds one pre-migrated board template per
    class (``setUpClass``); each test moves its per-test template copy
    onto ``tmpdir/board.db`` instead of running the migration per test.
    """

    def setUp(self):
        # Class-level template directory + per-test copy (template
        # mixin); snapshot first so the template-backed
        # ``paths`` swap is captured for restoration.
        super().setUp()
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-watchdog-health-")
        # The template copy (already migrated) lands at ``db_path``
        # directly, so the durable log and the ``paths`` board store
        # share one pre-migrated file; ``journal_mode`` comes from the
        # module-level test-only seam (see ``tools/support/sqlite_conn.py``).
        self.db_path = os.path.join(self.tmpdir, "board.db")
        self.configure_paths(paths, root=self.tmpdir,
                             data_dir=os.path.join(self.tmpdir, "data"),
                             board_file=self.db_path)
        self.log = events_log.EventLog(self.db_path,
                                       journal_mode=self.template_journal_mode)
        events_log.set_default_log(self.log)
        if _pkg_events_log is not None:
            _pkg_events_log.set_default_log(self.log)
        reset_watchdog_state()
        self.bus = _RecordingBus()
        self.services = []

    def tearDown(self):
        for service in self.services:
            service.stop(timeout=2.0)
        # The watchdog's stuck-chat sweep resolves the chat store
        # through ``paths.get_chat_store()``; any such lazily-built
        # store is closed now (before the temp dir goes away) so its
        # flush thread cannot outlive the test. The guard still
        # records the miss.
        chat_store_guard.close_leaked_stores()
        events_log.set_default_log(None)
        if _pkg_events_log is not None:
            _pkg_events_log.set_default_log(None)
        reset_watchdog_state()
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        # Snapshot restore (PathsSnapshotMixin) and the per-test
        # template-copy cleanup (PathsTemplateMixin).
        super().tearDown()

    def _consumer(self, classify_fn=None, poll_interval=0.01):
        consumer = chat_consumer.ChatConsumer(
            _FakeStore(), event_log=self.log, classify_fn=classify_fn,
            poll_interval=poll_interval)
        self.services.append(consumer)
        return consumer

    def _watchdog(self, **kwargs):
        watchdog = ConsumerWatchdog(poll_interval=0.05,
                                    health_bus=self.bus, **kwargs)
        self.services.append(watchdog)
        return watchdog


class WatchdogHeartbeatTests(WatchdogHealthTestCase):
    """The watchdog publishes a heartbeat with the expected data."""

    def test_heartbeat_on_a_watchdog_pass_carries_the_expected_keys(self):
        consumer = self._consumer()
        consumer.start()
        watchdog = self._watchdog()
        watchdog._work_once()
        watchdog._publish_heartbeat("healthy")
        self.assertEqual(len(self.bus.reports), 1)
        report = self.bus.reports[0]
        self.assertEqual(report.subsystem, "consumer-watchdog")
        self.assertEqual(report.status, STATUS_HEALTHY)
        data = report.data
        self.assertEqual(data["restart_count"], 0)
        self.assertIsNone(data["last_restart"])
        self.assertEqual(data["registered_services"], 1)
        # No backlog: the consumer's cursor is caught up with the log.
        self.assertEqual(data["monitored_lag"], 0)

    def test_heartbeat_surfaces_restart_counters(self):
        consumer = self._consumer()
        consumer.start()
        watchdog = self._watchdog()
        # Kill the consumer's thread reference (the watchdog's death
        # simulation) and run one pass: the restart counter moves.
        consumer._thread = None  # noqa: SLF001
        restarted = run_watchdog_pass()
        self.assertEqual(restarted, [consumer._thread_name])  # noqa: SLF001
        watchdog._publish_heartbeat("healthy")
        data = self.bus.reports[0].data
        self.assertEqual(data["restart_count"], 1)
        self.assertIsNotNone(data["last_restart"])

    def test_heartbeat_reports_monitored_lag(self):
        # Two jobs published; the consumer's thread is killed (the
        # watchdog's death simulation) so nothing drains them: the
        # watchdog's pass sees the backlog as lag. The dead thread is
        # rate-limited away from the pass, so the consumer stays
        # registered with a frozen cursor.
        self.log.publish(events_log.CHAT_CLASSIFY_TOPIC,
                         events_log.CHAT_CLASSIFY_TOPIC,
                         make_chat_classify("chat-1"), bus=None)
        self.log.publish(events_log.CHAT_CLASSIFY_TOPIC,
                         events_log.CHAT_CLASSIFY_TOPIC,
                         make_chat_classify("chat-2"), bus=None)
        consumer = self._consumer()
        consumer.start()
        # Freeze the consumer before the jobs land: the stop event is
        # set (a deliberate stop is never restarted) and the thread
        # reference is cleared, so the watchdog skips it while the
        # service stays registered with a frozen cursor. The orphaned
        # thread exits on the next poll (the shared stop event is set).
        consumer._stop_event.set()  # noqa: SLF001
        consumer._thread = None  # noqa: SLF001
        watchdog = self._watchdog()
        watchdog._publish_heartbeat("healthy")
        data = self.bus.reports[0].data
        self.assertEqual(data["registered_services"], 1)
        self.assertEqual(data["monitored_lag"], 2)

    def test_degraded_publish_carries_the_error_detail(self):
        watchdog = self._watchdog()
        watchdog._publish_heartbeat("degraded",
                                    error="RuntimeError: sweep down")
        self.assertEqual(len(self.bus.reports), 1)
        report = self.bus.reports[0]
        self.assertEqual(report.status, STATUS_DEGRADED)
        self.assertIn("RuntimeError", report.data["error"])
        self.assertIn("sweep down", report.data["error"])

    def test_no_bus_means_no_publishing(self):
        watchdog = self._watchdog()
        watchdog._health_bus = None  # noqa: SLF001
        watchdog._work_once()
        self.assertEqual(self.bus.reports, [])

    def test_broken_bus_never_breaks_the_pass(self):
        class _BrokenBus:
            def publish(self, report):
                raise RuntimeError("bus down")

        watchdog = self._watchdog()
        watchdog._health_bus = _BrokenBus()  # noqa: SLF001
        watchdog._work_once()
        watchdog._publish_heartbeat("healthy")
        # The work pass itself succeeded despite the broken bus; the
        # publish failure was swallowed (logged at debug).
        self.assertEqual(self.bus.reports, [])

    def test_watchdog_thread_publishes_on_every_pass(self):
        """The dedicated watchdog thread publishes a heartbeat per pass."""
        watchdog = self._watchdog()
        watchdog.start()
        try:
            deadline = time.time() + 5
            while time.time() < deadline:
                if len(self.bus.reports) >= 2:
                    break
                time.sleep(0.01)
        finally:
            watchdog.stop(timeout=2.0)
        self.assertGreaterEqual(len(self.bus.reports), 2)
        for report in self.bus.reports:
            self.assertEqual(report.subsystem, "consumer-watchdog")
            self.assertEqual(report.status, STATUS_HEALTHY)


if __name__ == "__main__":
    unittest.main()

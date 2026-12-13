#!/usr/bin/env python3
"""Tests for the coordinator's health publishing.

Covers:

* **Heartbeat on a housekeeping pass** — the coordinator publishes a
  ``healthy`` report with the expected data keys (``is_running``,
  ``current_feature_id``, ``current_run_id``, ``refresh_interval``,
  ``passes_completed``) after each pass.
* **Degraded on a raising pass** — a pass whose attention refresh or
  watch sweep raises publishes ``degraded`` with the error detail;
  the loop keeps going.
* **Best-effort publishing** — a missing bus disables publishing; a
  broken bus never breaks the loop.

The housekeeping loop is driven synchronously (``_run`` on the calling
thread with the stop event set by the patched wait), so no thread
timing is involved.

Run with:  python -m unittest ralphman.tests.test_coordinator_health -v
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401,E402

from coordinator_helpers import CoordinatorTestBase  # noqa: E402
from ralphman.health.report import (  # noqa: E402
    STATUS_DEGRADED,
    STATUS_HEALTHY,
)
from ralphman.coordinator.health import (  # noqa: E402
    COORDINATOR_SUBSYSTEM,
    coordinator_health_data,
    publish_coordinator_heartbeat,
)


class _RecordingBus:
    """A bus stand-in that records publishes without dispatching."""

    def __init__(self):
        self.reports = []

    def publish(self, report):
        self.reports.append(report)


class CoordinatorHeartbeatTests(CoordinatorTestBase):
    """The coordinator publishes a heartbeat with the expected data."""

    def _drive_one_pass(self, coordinator, bus):
        """Run ``_run`` synchronously for exactly one housekeeping pass.

        The stop event is set by the patched wait, so the loop exits
        right after the first pass published its heartbeat.
        """
        def wait_then_stop(t=None):
            coordinator._stop_event.set()
            return True

        coordinator._stop_event.wait = wait_then_stop
        coordinator.health_bus = bus
        coordinator._run()

    def test_heartbeat_on_a_housekeeping_pass_carries_the_expected_keys(self):
        bus = _RecordingBus()
        self._drive_one_pass(self.coordinator, bus)
        self.assertEqual(len(bus.reports), 1)
        report = bus.reports[0]
        self.assertEqual(report.subsystem, COORDINATOR_SUBSYSTEM)
        self.assertEqual(report.status, STATUS_HEALTHY)
        data = report.data
        # The loop runs on the calling thread here, so the thread is
        # not alive; the payload surfaces the flag verbatim.
        self.assertFalse(data["is_running"])
        self.assertIsNone(data["current_feature_id"])
        self.assertIsNone(data["current_run_id"])
        self.assertEqual(data["refresh_interval"], 0.02)
        self.assertEqual(data["passes_completed"], 1)

    def test_heartbeat_surfaces_an_in_flight_run(self):
        # The housekeeping pass itself never runs a pipeline (that is
        # the consumer thread's job), so the tracking fields are only
        # observable when something else set them: the payload must
        # surface them verbatim.
        self.coordinator._current_feature_id = "f1"
        self.coordinator._current_run_id = 42
        bus = _RecordingBus()
        self._drive_one_pass(self.coordinator, bus)
        data = bus.reports[0].data
        self.assertEqual(data["current_feature_id"], "f1")
        self.assertEqual(data["current_run_id"], 42)

    def test_degraded_when_the_attention_refresh_raises(self):
        def refresh_then_raise():
            raise RuntimeError("refresh exploded")

        self.coordinator.refresh_attention = refresh_then_raise
        bus = _RecordingBus()
        self._drive_one_pass(self.coordinator, bus)
        self.assertEqual(len(bus.reports), 1)
        report = bus.reports[0]
        self.assertEqual(report.status, STATUS_DEGRADED)
        self.assertIn("RuntimeError", report.data["error"])
        self.assertIn("refresh exploded", report.data["error"])
        # The pass still counted: the loop keeps going.
        self.assertEqual(report.data["passes_completed"], 1)

    def test_degraded_when_the_watch_sweep_raises(self):
        def sweep_then_raise():
            raise RuntimeError("sweep exploded")

        self.coordinator._watch_sweep = sweep_then_raise
        bus = _RecordingBus()
        self._drive_one_pass(self.coordinator, bus)
        self.assertEqual(len(bus.reports), 1)
        report = bus.reports[0]
        self.assertEqual(report.status, STATUS_DEGRADED)
        self.assertIn("RuntimeError", report.data["error"])
        self.assertIn("sweep exploded", report.data["error"])

    def test_both_steps_raising_joins_the_errors(self):
        def refresh_then_raise():
            raise RuntimeError("refresh exploded")

        def sweep_then_raise():
            raise RuntimeError("sweep exploded")

        self.coordinator.refresh_attention = refresh_then_raise
        self.coordinator._watch_sweep = sweep_then_raise
        bus = _RecordingBus()
        self._drive_one_pass(self.coordinator, bus)
        report = bus.reports[0]
        self.assertEqual(report.status, STATUS_DEGRADED)
        self.assertIn("refresh exploded", report.data["error"])
        self.assertIn("sweep exploded", report.data["error"])

    def test_no_bus_means_no_publishing(self):
        # The base coordinator has no bus; drive one pass and assert
        # nothing was published anywhere (the loop must not raise).
        self._drive_one_pass(self.coordinator, None)
        self.assertEqual(self.coordinator._passes_completed, 1)

    def test_broken_bus_never_breaks_the_loop(self):
        class _BrokenBus:
            def publish(self, report):
                raise RuntimeError("bus down")

        self._drive_one_pass(self.coordinator, _BrokenBus())
        # The pass completed despite the broken publish.
        self.assertEqual(self.coordinator._passes_completed, 1)

    def test_health_data_reads_are_side_effect_free(self):
        data = coordinator_health_data(self.coordinator)
        self.assertEqual(data, {
            "is_running": False,
            "current_feature_id": None,
            "current_run_id": None,
            "refresh_interval": 0.02,
            "passes_completed": 0,
        })

    def test_publish_helper_is_a_noop_without_a_bus(self):
        # Must not raise: a missing bus disables publishing entirely.
        publish_coordinator_heartbeat(self.coordinator, STATUS_HEALTHY)


if __name__ == "__main__":
    unittest.main()

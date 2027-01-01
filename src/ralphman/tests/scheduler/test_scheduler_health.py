#!/usr/bin/env python3
"""Tests for the scheduler's health publishing.

Covers:

* **Heartbeat on a loop pass** — the scheduler publishes a ``healthy``
  report with the expected data keys (``is_running``,
  ``current_card_id``, ``loop_worker_alive``, ``cards_completed``,
  ``cards_failed``) after each pass.
* **Degraded on a raising pass** — a pass that raises publishes
  ``degraded`` with the error detail; the loop keeps going.
* **Best-effort publishing** — a missing bus disables publishing; a
  broken bus never breaks the loop.

The loop is driven synchronously (``_run`` on the calling thread with
a stop event set by the fake runner), so no thread timing is involved.

Run with:  python -m unittest ralphman.tests.scheduler.test_scheduler_health -v
"""

from __future__ import annotations

import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Importing the helpers first puts the ralphman package dir (and the
# migrations dir) on sys.path, so the top-level ``scheduler`` and the
# repo-root ``shared`` package resolve.
from scheduler_helpers import FakeResult, SchedulerTestBase  # noqa: E402

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401,E402

from ralphman.scheduler import Scheduler  # noqa: E402
from ralphman.scheduler.health import (  # noqa: E402
    SCHEDULER_SUBSYSTEM,
    publish_scheduler_heartbeat,
    scheduler_health_data,
)
from ralphman.health.report import (  # noqa: E402
    STATUS_DEGRADED,
    STATUS_HEALTHY,
)


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]



class _RecordingBus:
    """A bus stand-in that records publishes without dispatching."""

    def __init__(self):
        self.reports = []

    def publish(self, report):
        self.reports.append(report)


class _StopAfterFirstCard:
    """Runner that stops the scheduler after the first card ran.

    Drives ``Scheduler._run`` synchronously on the calling thread: the
    first card runs, then the stop event is set so the loop exits
    after publishing that pass's heartbeat.
    """

    def __init__(self, scheduler):
        self.scheduler = scheduler
        self.calls = []

    def __call__(self, card, cancel_event, force_progress_event=None):
        self.calls.append(card["id"])
        self.scheduler._stop_event.set()
        return FakeResult("complete")


class SchedulerHeartbeatTests(SchedulerTestBase):
    """The scheduler publishes a heartbeat with the expected data."""

    def _scheduler(self, runner, bus=None):
        # Event the fake in-flight worker waits on before exiting, so
        # ``loop_worker_alive`` is observable in the heartbeat payload.
        self._hold_worker = threading.Event()
        return Scheduler(self.store, runner, poll_interval=0.01,
                         health_bus=bus)

    def test_heartbeat_on_a_loop_pass_carries_the_expected_keys(self):
        self.store.create_card("one", column="todo", feature_id=_fid(self.store))
        bus = _RecordingBus()
        scheduler = self._scheduler(None, bus=bus)
        # The runner stops the scheduler after the first card ran.
        scheduler.loop_runner = _StopAfterFirstCard(scheduler)
        scheduler._run()
        self.assertEqual(len(bus.reports), 1)
        report = bus.reports[0]
        self.assertEqual(report.subsystem, SCHEDULER_SUBSYSTEM)
        self.assertEqual(report.status, STATUS_HEALTHY)
        data = report.data
        self.assertIn("is_running", data)
        self.assertIsNone(data["current_card_id"])
        self.assertFalse(data["loop_worker_alive"])
        self.assertEqual(data["cards_completed"], 1)
        self.assertEqual(data["cards_failed"], 0)

    def test_heartbeat_surfaces_the_in_flight_card(self):
        # Design (settled): the heartbeat publishes *after* the pass
        # completes, and ``_apply_result`` clears the in-flight marker
        # on every terminal status — so on a healthy pass
        # ``current_card_id`` is always None. The marker is only
        # observable when the pass raises *before* the lifecycle apply
        # finishes: the degraded publish then carries the card id. The
        # card itself stays in ``wip`` (the thread-death crash guard
        # does not fire on a raising pass — see the stamp test below).
        # This test pins that contract.
        card = self.store.create_card("one", column="todo", feature_id=_fid(self.store))
        card_id = card["id"]
        bus = _RecordingBus()
        scheduler = self._scheduler(None, bus=bus)

        # The runner stops the loop after the first card ran, so the
        # loop exits right after the degraded publish.
        def runner(card_, cancel_event, force_progress_event=None):
            scheduler._stop_event.set()
            return FakeResult("complete")

        scheduler.loop_runner = runner

        # The lifecycle apply raises: the in-flight marker stays set
        # (the production code deliberately does not clear it when the
        # apply crashes), so the degraded publish carries the card id.
        def apply_then_raise(card_id_, result):
            raise RuntimeError("apply exploded")

        scheduler._apply_result = apply_then_raise
        scheduler._run()

        # One report: the degraded in-flight pass (the runner set the
        # stop event, so the loop exits after publishing it).
        self.assertEqual(len(bus.reports), 1)
        report = bus.reports[0]
        self.assertEqual(report.status, STATUS_DEGRADED)
        self.assertEqual(report.data["current_card_id"], card_id)
        self.assertIn("RuntimeError", report.data["error"])
        self.assertIn("apply exploded", report.data["error"])
        # The card stays in ``wip``: the per-pass handler caught the
        # exception, so the thread-death stamp guard never ran. The
        # marker is deliberately left set (the degraded publish above
        # proves it), and startup recovery is the backstop.
        moved = self.store.get_card(card_id)
        self.assertEqual(moved["column"], "wip")

    def test_thread_death_stamps_the_in_flight_card(self):
        # The counterpart guard: a ``BaseException`` escaping the loop
        # kills the thread, and the crash guard stamps the in-flight
        # card with the real error before re-raising.
        card = self.store.create_card("one", column="todo", feature_id=_fid(self.store))
        card_id = card["id"]
        bus = _RecordingBus()
        scheduler = self._scheduler(None, bus=bus)

        class _ThreadKiller(BaseException):
            pass

        def runner(card_, cancel_event, force_progress_event=None):
            raise _ThreadKiller("thread killer")

        scheduler.loop_runner = runner
        # The runner's exception is converted to a failed result by
        # the worker wrapper, so raise from the lifecycle apply
        # instead — a BaseException there escapes the per-pass
        # handler and reaches the outer guard.
        def apply_then_die(card_id_, result):
            raise _ThreadKiller("thread killer")

        scheduler._apply_result = apply_then_die
        with self.assertRaises(_ThreadKiller):
            scheduler._run()
        moved = self.store.get_card(card_id)
        self.assertEqual(moved["column"], "failed")
        self.assertIn("thread killer", moved["error"] or "")
        # The guard cleared the in-flight marker after the stamp.
        self.assertIsNone(scheduler.current_card_id)

    def test_healthy_pass_clears_the_in_flight_marker(self):
        # The counterpart of the in-flight test: on a *healthy* pass
        # the lifecycle apply clears the marker, so the heartbeat
        # publishes ``current_card_id: None`` — the in-flight card is
        # only observable on a degraded (raising) pass.
        self.store.create_card("one", column="todo", feature_id=_fid(self.store))
        bus = _RecordingBus()
        scheduler = self._scheduler(None, bus=bus)
        scheduler.loop_runner = _StopAfterFirstCard(scheduler)
        scheduler._run()
        self.assertEqual(len(bus.reports), 1)
        self.assertEqual(bus.reports[0].status, STATUS_HEALTHY)
        self.assertIsNone(bus.reports[0].data["current_card_id"])

    def test_degraded_publish_carries_the_error_detail(self):
        self.store.create_card("one", column="todo", feature_id=_fid(self.store))
        bus = _RecordingBus()
        scheduler = self._scheduler(None, bus=bus)

        # Deterministic drive: the idle-path wait stops the loop after
        # the first pass published its heartbeat. The runner's
        # exception is caught by the worker wrapper and converted to a
        # failed result (the production path), so to exercise the
        # degraded pass we raise from a hook the loop calls directly on
        # the scheduler thread — the card pick.
        def wait_then_stop(t=None):
            # Stop the loop after the first (raising) pass published
            # its heartbeat: the pick raises on the first call, and
            # the idle-path wait (reached on the second pass, when
            # the pick is restored) stops the loop.
            scheduler._stop_event.set()
            return True

        scheduler._stop_event.wait = wait_then_stop
        original_pick = scheduler._next_todo_card
        picks = []

        def pick_then_raise():
            picks.append(True)
            if len(picks) == 1:
                raise RuntimeError("loop exploded")
            return original_pick()

        scheduler._next_todo_card = pick_then_raise
        # The second pass finds no card (the first one moved to wip),
        # so the idle-path wait stops the loop; give the runner a
        # trivial result in case a card is ever picked.
        scheduler.loop_runner = lambda card, cancel_event, force_progress_event=None: FakeResult(
            "complete")
        scheduler._run()
        self.assertEqual(len(bus.reports), 2)
        report = bus.reports[0]
        self.assertEqual(report.status, STATUS_DEGRADED)
        self.assertIn("RuntimeError", report.data["error"])
        self.assertIn("loop exploded", report.data["error"])

    def test_no_bus_means_no_publishing(self):
        self.store.create_card("one", column="todo", feature_id=_fid(self.store))
        scheduler = self._scheduler(None)

        def runner(card, cancel_event, force_progress_event=None):
            scheduler._stop_event.set()
            return FakeResult("complete")

        scheduler.loop_runner = runner
        scheduler._run()  # must not raise with health_bus=None

    def test_broken_bus_never_breaks_the_loop(self):
        class _BrokenBus:
            def publish(self, report):
                raise RuntimeError("bus down")

        self.store.create_card("one", column="todo", feature_id=_fid(self.store))
        scheduler = self._scheduler(None, bus=_BrokenBus())
        runner = _StopAfterFirstCard(scheduler)
        scheduler.loop_runner = runner
        scheduler._run()  # must not raise despite the broken bus
        self.assertEqual(len(runner.calls), 1)

    def test_health_data_reads_are_side_effect_free(self):
        self.store.create_card("one", column="todo", feature_id=_fid(self.store))
        scheduler = self._scheduler(None)
        data = scheduler_health_data(scheduler)
        self.assertEqual(data, {
            "is_running": False,
            "current_card_id": None,
            "loop_worker_alive": False,
            "cards_completed": 0,
            "cards_failed": 0,
        })

    def test_publish_helper_is_a_noop_without_a_bus(self):
        scheduler = self._scheduler(None)
        # Must not raise: a missing bus disables publishing entirely.
        publish_scheduler_heartbeat(scheduler, STATUS_HEALTHY)


if __name__ == "__main__":
    unittest.main()

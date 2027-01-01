#!/usr/bin/env python3
"""Unit tests for liveness-aware wip recovery (ralphman/scheduler/recovery.py).

Covers the verification matrix from the goal:

* wip card with fresh heartbeat evidence stays in wip;
* wip card with fresh goal-event evidence stays in wip;
* wip card with no evidence for less than the window stays (deferred);
* card with no evidence beyond the window is failed;
* deferred card that regains evidence stays;
* deferred card that stays dead is failed on the sweep tick;
* false-dead guard: evidence that goes stale beyond the window fails.

Liveness is fully injectable (fake evidence callables + ``FakeClock``),
so no real wall-clock dependency and no other processes are involved.

Run with:  python -m unittest ralphman.tests.scheduler.test_scheduler_recovery -v
"""

from __future__ import annotations

import sys
import os
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from scheduler_helpers import FakeRunner, SchedulerTestBase  # noqa: E402
from ralphman.shared.testing import FakeClock  # noqa: E402
from ralphman.health.bus import HealthBus  # noqa: E402
from ralphman.health.report import HealthReport  # noqa: E402
from ralphman.scheduler import RECOVERY_ERROR, Scheduler  # noqa: E402
from ralphman.scheduler.recovery import (  # noqa: E402
    LivenessChecker,
    RecoverySweep,
    sweep_deferred,
)

try:
    from tools import sqlite_conn
except ImportError:  # server layout
    _root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if _root not in sys.path:
        sys.path.insert(0, _root)
    from tools import sqlite_conn


#: The window every test constructs the checker with.
WINDOW = 60.0


def _insert_goal_event(path: str, created: float) -> None:
    """Write one row into a card's goal-database ``events`` table."""
    with sqlite_conn.connection(path) as conn:
        conn.execute(
            "INSERT INTO events (iteration, kind, step, payload, created) "
            "VALUES (1, 'test', 1, '{}', ?)", (created,))


class RecoveryTestBase(SchedulerTestBase):
    """Shared helpers: build a scheduler with an injectable checker."""

    def make_checker(self, clock: FakeClock, heartbeat=None,
                     goal_events=None, health_bus=None) -> LivenessChecker:
        return LivenessChecker(
            self.store, clock=clock, window=WINDOW,
            heartbeat_evidence=heartbeat, goal_event_evidence=goal_events,
            health_bus=health_bus)

    def make_wip(self, title: str = "wip card", started_at=None) -> dict:
        """Create a todo card, move it to wip, optionally stamp started_at."""
        card = self.make_todo(title)
        self.store.move_card(card["id"], "wip", reason="scheduler")
        if started_at is not None:
            from types import SimpleNamespace
            from ralphman.scheduler.lifecycle import set_card_fields
            set_card_fields(SimpleNamespace(store=self.store), card["id"],
                            started_at=started_at)
        return self.store.get_card(card["id"])

    def build_scheduler(self, checker: LivenessChecker) -> Scheduler:
        """A scheduler wired with the given checker (for recover/sweep)."""
        scheduler = Scheduler(self.store, FakeRunner([]))
        scheduler._recovery_checker = checker
        scheduler._recovery_sweep = RecoverySweep(self.store, checker)
        return scheduler


class RecoverEvidenceTest(RecoveryTestBase):
    def test_fresh_heartbeat_evidence_keeps_card_in_wip(self):
        clock = FakeClock(1000.0)
        card = self.make_wip("fresh-heartbeat", started_at=900.0)
        bus = HealthBus()
        bus.publish(HealthReport(
            subsystem="scheduler", status="healthy", published_at=990.0,
            data={"current_card_id": card["id"]}))
        scheduler = self.build_scheduler(
            self.make_checker(clock, health_bus=bus))
        recovered = scheduler.recover()
        self.assertEqual(recovered, [])
        self.assertEqual(self.store.get_card(card["id"])["column"], "wip")
        self.assertEqual(scheduler._recovery_sweep.deferred_ids,
                         [card["id"]])

    def test_fresh_goal_event_evidence_keeps_card_in_wip(self):
        clock = FakeClock(1000.0)
        card = self.make_wip("fresh-goal-events", started_at=900.0)
        _insert_goal_event(card["goal_db"], 995.0)
        scheduler = self.build_scheduler(
            self.make_checker(clock, heartbeat=lambda cid, now: None))
        recovered = scheduler.recover()
        self.assertEqual(recovered, [])
        self.assertEqual(self.store.get_card(card["id"])["column"], "wip")
        self.assertEqual(scheduler._recovery_sweep.deferred_ids,
                         [card["id"]])

    def test_no_evidence_within_window_defers(self):
        # started_at is recent, so the absence is not yet established.
        clock = FakeClock(1000.0)
        card = self.make_wip("deferred", started_at=980.0)
        scheduler = self.build_scheduler(
            self.make_checker(clock, heartbeat=lambda cid, now: None,
                              goal_events=lambda cid, now: None))
        recovered = scheduler.recover()
        self.assertEqual(recovered, [])
        self.assertEqual(self.store.get_card(card["id"])["column"], "wip")
        self.assertEqual(scheduler._recovery_sweep.deferred_ids,
                         [card["id"]])

    def test_no_evidence_beyond_window_fails_immediately(self):
        clock = FakeClock(1000.0)
        # started_at is well beyond the window: the card never proved
        # recent aliveness, so startup recovery fails it right away.
        card = self.make_wip("long-dead", started_at=1000.0 - 10 * WINDOW)
        scheduler = self.build_scheduler(
            self.make_checker(clock, heartbeat=lambda cid, now: None,
                              goal_events=lambda cid, now: None))
        recovered = scheduler.recover()
        self.assertEqual(recovered, [card["id"]])
        dead = self.store.get_card(card["id"])
        self.assertEqual(dead["column"], "failed")
        self.assertEqual(dead["exit_status"], "failed")
        self.assertEqual(dead["error"], RECOVERY_ERROR)
        self.assertEqual(scheduler._recovery_sweep.deferred_ids, [])

    def test_stale_heartbeat_beyond_window_fails_false_dead_owner(self):
        # False-dead guard: the heartbeat names the card but went
        # stale beyond the window (the owner wedged while the process
        # kept publishing); recovery must eventually fail it.
        clock = FakeClock(1000.0)
        card = self.make_wip("wedged-owner", started_at=990.0)
        scheduler = self.build_scheduler(self.make_checker(
            clock, heartbeat=lambda cid, now: 990.0 - 10 * WINDOW,
            goal_events=lambda cid, now: None))
        recovered = scheduler.recover()
        self.assertEqual(recovered, [card["id"]])
        self.assertEqual(self.store.get_card(card["id"])["column"], "failed")


class DeferredSweepTest(RecoveryTestBase):
    def test_deferred_card_that_regains_evidence_stays(self):
        clock = FakeClock(1000.0)
        card = self.make_wip("regains", started_at=995.0)
        evidence = {"heartbeat": None}
        scheduler = self.build_scheduler(self.make_checker(
            clock, heartbeat=lambda cid, now: evidence["heartbeat"],
            goal_events=lambda cid, now: None))
        self.assertEqual(scheduler.recover(), [])
        # First tick: still no evidence, but the absence was only
        # observed just now — the failure is deferred.
        self.assertEqual(sweep_deferred(scheduler), [])
        self.assertEqual(self.store.get_card(card["id"])["column"], "wip")
        # The loop reports life again and keeps refreshing its
        # evidence: the card stays in wip across many ticks.
        for _ in range(5):
            clock.advance(WINDOW / 4.0)
            evidence["heartbeat"] = clock.now()
            self.assertEqual(sweep_deferred(scheduler), [])
            self.assertEqual(self.store.get_card(card["id"])["column"],
                             "wip")
        # When the refreshing evidence stops being refreshed and goes
        # stale beyond the window (the owner wedged again), the sweep
        # fails it: bounded staleness guarantees eventual failure.
        clock.advance(WINDOW + 1.0)
        self.assertEqual(sweep_deferred(scheduler), [card["id"]])
        self.assertEqual(self.store.get_card(card["id"])["column"],
                         "failed")

    def test_deferred_card_that_stays_dead_fails_on_sweep_tick(self):
        clock = FakeClock(1000.0)
        card = self.make_wip("stays-dead", started_at=995.0)
        scheduler = self.build_scheduler(self.make_checker(
            clock, heartbeat=lambda cid, now: None,
            goal_events=lambda cid, now: None))
        self.assertEqual(scheduler.recover(), [])
        # First tick records the absence without failing yet.
        self.assertEqual(sweep_deferred(scheduler), [])
        self.assertEqual(self.store.get_card(card["id"])["column"], "wip")
        # Once the absence spans the window, the tick fails the card.
        clock.advance(WINDOW + 1.0)
        self.assertEqual(sweep_deferred(scheduler), [card["id"]])
        dead = self.store.get_card(card["id"])
        self.assertEqual(dead["column"], "failed")
        self.assertIn(RECOVERY_ERROR, dead["error"])
        # The error names the specific evidence that was missing.
        self.assertIn("no goal events recorded", dead["error"])
        self.assertEqual(scheduler._recovery_sweep.deferred_ids, [])

    def test_sweep_drops_cards_that_left_wip_quietly(self):
        clock = FakeClock(1000.0)
        card = self.make_wip("moved", started_at=995.0)
        scheduler = self.build_scheduler(self.make_checker(
            clock, heartbeat=lambda cid, now: None,
            goal_events=lambda cid, now: None))
        scheduler.recover()
        self.assertEqual(scheduler._recovery_sweep.deferred_ids,
                         [card["id"]])
        # The goal was stopped and the card moved out of wip (the
        # ``stop`` reason is the scheduler-side path): the sweep drops
        # it and the tick is a no-op (no failure recorded).
        self.store.move_card(card["id"], "todo", reason="stop",
                             exit_status="stopped", error="")
        self.assertEqual(sweep_deferred(scheduler), [])
        self.assertEqual(scheduler._recovery_sweep.deferred_ids, [])

    def test_sweep_is_a_noop_with_nothing_deferred(self):
        clock = FakeClock(1000.0)
        scheduler = self.build_scheduler(self.make_checker(
            clock, heartbeat=lambda cid, now: None,
            goal_events=lambda cid, now: None))
        self.assertEqual(sweep_deferred(scheduler), [])


class DefaultEvidenceSourceTest(RecoveryTestBase):
    """The default evidence sources read the real wiring shapes."""

    def test_default_heartbeat_source_reads_health_bus(self):
        card = self.make_wip("bus-card")
        bus = HealthBus()
        bus.publish(HealthReport(
            subsystem="scheduler", status="healthy", published_at=0.0,
            data={"current_card_id": card["id"]}))
        checker = LivenessChecker(self.store, health_bus=bus)
        self.assertEqual(checker.heartbeat_evidence(card["id"], 1.0), 0.0)
        self.assertIsNone(checker.heartbeat_evidence("other-card", 1.0))

    def test_default_goal_event_source_reads_goal_database(self):
        card = self.make_wip("db-card")
        _insert_goal_event(card["goal_db"], 123.0)
        checker = LivenessChecker(self.store)
        self.assertEqual(checker.goal_event_evidence(card["id"], 0.0), 123.0)
        # A card without a goal database file contributes no evidence.
        self.assertIsNone(checker.goal_event_evidence("missing-card", 0.0))


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Dependency-gating and recovery tests for the scheduler.

Split out of ``test_scheduler.py`` (file-size limit): the pick-gating
area (``depends_on`` links keep todo cards blocked until every
dependency reaches ``done``) and startup crash recovery, which both
ride the pick/recover machinery of :mod:`scheduler` rather than the
run lifecycle.

The loop engine is injected as a fake runner, so no network, no model,
and no subprocesses are involved.

Run with:  python -m unittest ralphman.tests.scheduler.test_scheduler_gating_recovery -v
"""

from __future__ import annotations

import sys
import os
import unittest

# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401
from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from ralphman.tests.scheduler_helpers import FakeResult, FakeRunner, SchedulerTestBase
from ralphman.scheduler import RECOVERY_ERROR, Scheduler

def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]


class DependencyGatingTest(SchedulerTestBase):
    """The scheduler skips todo cards blocked by depends_on links."""

    def test_eligible_pick_order_with_dependencies(self):
        dep = self.store.create_card("dependency", column="backlog", feature_id=_fid(self.store))
        dependent = self.make_todo("dependent", position=1.0)
        free = self.make_todo("free", position=2.0)
        self.store.add_link(dependent["id"], dep["id"], "depends_on")
        runner = FakeRunner([FakeResult("complete"), "wait"])
        scheduler = Scheduler(self.store, runner, poll_interval=0.01)
        scheduler.start()
        try:
            # The blocked dependent is skipped: the free card runs first.
            self.assertTrue(self.wait_for(
                lambda: runner.calls and runner.calls[0][0] == free["id"]))
            # Once the dependency is done, the dependent becomes eligible.
            self.store.move_card(dep["id"], "done", reason="user")
            self.assertTrue(self.wait_for(
                lambda: len(runner.calls) > 1
                and runner.calls[1][0] == dependent["id"]))
        finally:
            scheduler.stop()
        self.assertEqual(self.store.get_card(free["id"])["column"], "done")

    def test_blocked_card_skipped_in_favour_of_lower_priority_eligible(self):
        blocked = self.make_todo("blocked", position=1.0)
        dep = self.make_todo("dependency", position=2.0)
        self.store.add_link(blocked["id"], dep["id"], "depends_on")
        # A permanent second blocker keeps the card blocked even after
        # ``dep`` completes: ``blocked_cards()`` only reports a todo
        # card while *some* depends_on link is unmet, so without this
        # the card would become eligible the moment ``dep`` is done and
        # the scheduler would pick it (the old fixed sleep masked that
        # window). The blocker stays in backlog forever, mirroring the
        # ``test_all_blocked_scheduler_stays_idle`` fixture.
        blocker = self.store.create_card("blocker", column="backlog", feature_id=_fid(self.store))
        self.store.add_link(blocked["id"], blocker["id"], "depends_on")
        # The scripted "wait" result for the second call simulates a
        # loop that observes a user stop: ``stop()`` sets its cancel
        # event, the runner returns "stopped", and the scheduler moves
        # the card to "failed". The final assertion below only holds
        # while the blocked card is never picked, so the idle-cycle
        # observation window must elapse *before* the stop.
        runner = FakeRunner([FakeResult("complete"), "wait"])
        scheduler = Scheduler(self.store, runner, poll_interval=0.01)
        scheduler.start()
        try:
            # The lower-position blocked card is skipped for the
            # higher-position eligible one.
            self.assertTrue(self.wait_for(
                lambda: runner.calls and runner.calls[0][0] == dep["id"]))
            # Condition-based wait: several idle poll cycles must pass
            # without the blocked card being picked.
            self.assertTrue(self._wait_idle(scheduler))
        finally:
            scheduler.stop()
        self.assertEqual(self.store.get_card(blocked["id"])["column"], "todo")

    def test_all_blocked_scheduler_stays_idle(self):
        dep = self.make_todo("dependency", position=1.0)
        dependent = self.make_todo("dependent", position=2.0)
        self.store.add_link(dependent["id"], dep["id"], "depends_on")
        # The dependency itself is blocked by a card outside todo.
        outside = self.store.create_card("outside", column="backlog", feature_id=_fid(self.store))
        self.store.add_link(dep["id"], outside["id"], "depends_on")
        runner = FakeRunner([])
        scheduler = Scheduler(self.store, runner, poll_interval=0.01)
        scheduler.start()
        try:
            # Condition-based wait instead of a fixed sleep: observe
            # several idle poll cycles (each cycle is one
            # ``poll_interval`` wait) so a spurious pick would surface.
            self.assertTrue(self._wait_idle(scheduler))
        finally:
            scheduler.stop()
        self.assertEqual(runner.calls, [])
        self.assertIsNone(scheduler.current_card_id)
        self.assertEqual(self.store.get_card(dependent["id"])["column"], "todo")
        self.assertEqual(self.store.get_card(dep["id"])["column"], "todo")
        # No movement history was written: only the create rows exist.
        self.assertEqual(
            [h["to_column"] for h in self.store.card_history(dependent["id"])],
            ["todo"])
        self.assertEqual(
            [h["to_column"] for h in self.store.card_history(dep["id"])],
            ["todo"])

    def test_dependency_done_unblocks_dependent_on_next_poll(self):
        dep = self.make_todo("dependency", position=1.0)
        dependent = self.make_todo("dependent", position=2.0)
        self.store.add_link(dependent["id"], dep["id"], "depends_on")
        runner = FakeRunner([FakeResult("complete"), FakeResult("complete")])
        scheduler = Scheduler(self.store, runner, poll_interval=0.01)
        scheduler.start()
        try:
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(dep["id"])["column"] == "done"))
            # The dependent runs next, without any manual intervention.
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(dependent["id"])["column"]
                == "done"))
        finally:
            scheduler.stop()
        self.assertEqual([call[0] for call in runner.calls],
                         [dep["id"], dependent["id"]])

    def test_dependency_failing_leaves_dependents_blocked(self):
        dep = self.make_todo("dependency", position=1.0)
        dependent = self.make_todo("dependent", position=2.0)
        self.store.add_link(dependent["id"], dep["id"], "depends_on")
        runner = FakeRunner([FakeResult("failed", error="boom"), "wait"])
        scheduler = Scheduler(self.store, runner, poll_interval=0.01)
        scheduler.start()
        try:
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(dep["id"])["column"] == "failed"))
            # Condition-based wait: several idle poll cycles must pass
            # without the dependent being picked.
            self.assertTrue(self._wait_idle(scheduler))
        finally:
            scheduler.stop()
        # The dependent stays blocked: no automatic movement.
        self.assertEqual(self.store.get_card(dependent["id"])["column"], "todo")
        self.assertEqual([call[0] for call in runner.calls], [dep["id"]])
        blocked = self.store.blocked_cards()
        self.assertEqual([entry["id"] for entry in blocked], [dependent["id"]])


class RecoverTest(SchedulerTestBase):
    def test_recover_moves_stale_wip_cards_to_failed(self):
        stale = self.make_todo("stale")
        self.store.move_card(stale["id"], "wip", reason="scheduler")
        fresh = self.make_todo("fresh")  # stays in todo
        scheduler = Scheduler(self.store, FakeRunner([]))
        recovered = scheduler.recover()
        self.assertEqual(recovered, [stale["id"]])
        card = self.store.get_card(stale["id"])
        self.assertEqual(card["column"], "failed")
        self.assertEqual(card["exit_status"], "failed")
        self.assertEqual(card["error"], RECOVERY_ERROR)
        self.assertIsNotNone(card["finished_at"])
        history = self.store.card_history(stale["id"])
        self.assertEqual(history[-1]["reason"], "recovery")
        self.assertEqual(self.store.get_card(fresh["id"])["column"], "todo")

    def test_recover_publishes_card_moved_on_board_channel(self):
        stale = self.make_todo("stale")
        self.store.move_card(stale["id"], "wip", reason="scheduler")
        queue_ = self.subscribe_board()
        scheduler = Scheduler(self.store, FakeRunner([]))
        recovered = scheduler.recover()
        self.assertEqual(recovered, [stale["id"]])
        # Recovery publishes exactly one card_moved (wip -> failed).
        events = self.collect_board_events(queue_, expected=1)
        moved = [e for e in events if e["type"] == "card_moved"]
        self.assertEqual(len(moved), 1)
        card = moved[0]["payload"]["card"]
        self.assertEqual(card["id"], stale["id"])
        self.assertEqual(card["column"], "failed")

    def test_recover_with_no_wip_cards_is_a_noop(self):
        self.make_todo("todo card")
        scheduler = Scheduler(self.store, FakeRunner([]))
        self.assertEqual(scheduler.recover(), [])


if __name__ == "__main__":
    unittest.main()

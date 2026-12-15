#!/usr/bin/env python3
"""Unit tests for the in-server scheduler (ralphman/scheduler.py).

The loop engine is injected as a fake runner, so no network, no model,
and no subprocesses are involved. Shared harness (``FakeRunner``,
``SchedulerTestBase``) lives in ``scheduler_helpers.py``.

Run with:  python -m unittest ralphman.tests.test_scheduler -v
"""

from __future__ import annotations

import sys
import os
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from scheduler_helpers import FakeResult, FakeRunner, SchedulerTestBase  # noqa: E402
import events_log  # noqa: E402
from scheduler import RECOVERY_ERROR, Scheduler  # noqa: E402


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]



class SelectionTest(SchedulerTestBase):
    def test_picks_lowest_position_todo_card_and_moves_it_to_wip(self):
        first = self.make_todo("first", position=1.0)
        second = self.make_todo("second", position=2.0)
        self.store.create_card("backlog card", column="backlog", feature_id=_fid(self.store))
        # The second card's loop blocks until cancelled, so it stays in
        # wip while the first card's outcome is asserted.
        runner = FakeRunner([FakeResult("complete"), "wait"])
        scheduler = Scheduler(self.store, runner, poll_interval=0.01)
        scheduler.start()
        try:
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(first["id"])["column"] == "done"))
            # The lowest-position card ran first; the higher one is next.
            self.assertEqual(runner.calls[0][0], first["id"])
            self.assertTrue(self.wait_for(
                lambda: scheduler.current_card_id == second["id"]))
            self.assertEqual(self.store.get_card(second["id"])["column"], "wip")
        finally:
            scheduler.stop()
        self.assertEqual(self.store.get_card(first["id"])["column"], "done")

    def test_started_at_is_recorded_while_running(self):
        card = self.make_todo("slow")
        runner = FakeRunner(["wait"])
        scheduler = Scheduler(self.store, runner, poll_interval=0.01)
        scheduler.start()
        try:
            self.assertTrue(self.wait_for(
                lambda: scheduler.current_card_id == card["id"]))
            running = self.store.get_card(card["id"])
            self.assertEqual(running["column"], "wip")
            self.assertIsNotNone(running["started_at"])
        finally:
            scheduler.stop()
        finished = self.store.get_card(card["id"])
        self.assertIsNotNone(finished["finished_at"])


class HookLoggingTest(SchedulerTestBase):
    """A raising scheduler hook is logged, not swallowed."""

    def test_raising_eligibility_hook_logs_warning_with_card_id(self):
        card = self.make_todo("hooked", position=1.0)

        def bad_hook(c):
            raise RuntimeError("eligibility exploded")

        scheduler = Scheduler(self.store, FakeRunner([]),
                              eligibility=bad_hook)
        with self.assertLogs("ralphman.scheduler", level="WARNING") as logs:
            self.assertFalse(scheduler._eligible(card))
        self.assertTrue(any(card["id"] in line
                            for line in logs.output))
        self.assertTrue(any("eligibility exploded" in line
                            for line in logs.output))

    def test_raising_order_key_hook_logs_warning_and_falls_back(self):
        card = self.make_todo("hooked", position=2.0)

        def bad_hook(c):
            raise RuntimeError("order exploded")

        scheduler = Scheduler(self.store, FakeRunner([]),
                              order_key=bad_hook)
        with self.assertLogs("ralphman.scheduler", level="WARNING") as logs:
            key = scheduler._order_key(card)
        # The fallback keeps the control flow: position-based ordering.
        self.assertEqual(key, (card["position"], card["id"]))
        self.assertTrue(any(card["id"] in line
                            for line in logs.output))
        self.assertTrue(any("order exploded" in line
                            for line in logs.output))


class LifecycleTest(SchedulerTestBase):
    def test_complete_moves_card_to_done(self):
        card = self.make_todo("done card")
        runner = FakeRunner([FakeResult("complete")])
        scheduler = Scheduler(self.store, runner, poll_interval=0.01)
        scheduler.start()
        try:
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(card["id"])["column"] == "done"))
        finally:
            scheduler.stop()
        finished = self.store.get_card(card["id"])
        self.assertEqual(finished["exit_status"], "complete")
        self.assertIsNotNone(finished["finished_at"])
        history = self.store.card_history(card["id"])
        self.assertEqual(history[-1]["to_column"], "done")
        self.assertEqual(history[-1]["reason"], "scheduler")

    def test_failed_moves_card_to_failed_with_error(self):
        card = self.make_todo("bad card")
        runner = FakeRunner([FakeResult("failed", error="boom")])
        scheduler = Scheduler(self.store, runner, poll_interval=0.01)
        scheduler.start()
        try:
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(card["id"])["column"] == "failed"))
        finally:
            scheduler.stop()
        finished = self.store.get_card(card["id"])
        self.assertEqual(finished["exit_status"], "failed")
        self.assertEqual(finished["error"], "boom")
        self.assertIsNotNone(finished["finished_at"])

    def test_stopped_moves_card_to_failed_with_stopped_status(self):
        card = self.make_todo("stopped card")
        runner = FakeRunner([FakeResult("stopped")])
        scheduler = Scheduler(self.store, runner, poll_interval=0.01)
        scheduler.start()
        try:
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(card["id"])["column"] == "failed"))
        finally:
            scheduler.stop()
        finished = self.store.get_card(card["id"])
        self.assertEqual(finished["exit_status"], "stopped")
        self.assertIsNotNone(finished["finished_at"])

    def test_scheduler_continues_after_stopped_card(self):
        first = self.make_todo("first", position=1.0)
        second = self.make_todo("second", position=2.0)
        runner = FakeRunner([FakeResult("stopped"), FakeResult("complete")])
        scheduler = Scheduler(self.store, runner, poll_interval=0.01)
        scheduler.start()
        try:
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(second["id"])["column"] == "done"))
        finally:
            scheduler.stop()
        self.assertEqual(self.store.get_card(first["id"])["exit_status"],
                         "stopped")
        self.assertEqual(self.store.get_card(second["id"])["exit_status"],
                         "complete")

    def test_scheduler_continues_after_failed_card(self):
        first = self.make_todo("first", position=1.0)
        second = self.make_todo("second", position=2.0)
        runner = FakeRunner([FakeResult("failed", error="boom"),
                             FakeResult("complete")])
        scheduler = Scheduler(self.store, runner, poll_interval=0.01)
        scheduler.start()
        try:
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(second["id"])["column"] == "done"))
        finally:
            scheduler.stop()
        self.assertEqual(self.store.get_card(first["id"])["exit_status"],
                         "failed")

    def test_lifecycle_moves_publish_card_moved_and_goal_transition(self):
        # One card per lifecycle outcome: complete -> done, stopped ->
        # failed, failed -> failed. Every scheduler move must publish
        # card_moved on the board channel with the API-layer payload
        # shape ({"card": ...}) AND a goal.transition topic row (goal
        # 83) so the watch dispatcher's fast hook path fires.
        done_card = self.make_todo("done card", position=1.0)
        stopped_card = self.make_todo("stopped card", position=2.0)
        failed_card = self.make_todo("failed card", position=3.0)
        queue_ = self.subscribe_board()
        topic_queue = self.subscribe_topic(events_log.GOAL_TRANSITION_TOPIC)
        runner = FakeRunner([FakeResult("complete"), FakeResult("stopped"),
                             FakeResult("failed", error="boom")])
        scheduler = Scheduler(self.store, runner, poll_interval=0.01)
        scheduler.start()
        try:
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(failed_card["id"])["column"]
                == "failed"))
        finally:
            scheduler.stop()
        # Three lifecycle moves -> exactly six card_moved publishes
        # (wip + terminal per card); the blocking read returns as soon
        # as the sixth lands.
        events = self.collect_board_events(queue_, expected=6)
        moved = [e for e in events if e["type"] == "card_moved"]
        by_id = {e["payload"]["card"]["id"]: e["payload"]["card"]
                 for e in moved}
        self.assertEqual(set(by_id), {done_card["id"], stopped_card["id"],
                                      failed_card["id"]})
        # The wip move and the terminal move both published for each
        # card; the terminal payload carries the final column.
        self.assertEqual(by_id[done_card["id"]]["column"], "done")
        self.assertEqual(by_id[stopped_card["id"]]["column"], "failed")
        self.assertEqual(by_id[failed_card["id"]]["column"], "failed")
        for card_id in (done_card["id"], stopped_card["id"],
                        failed_card["id"]):
            columns = sorted(e["payload"]["card"]["column"]
                             for e in moved
                             if e["payload"]["card"]["id"] == card_id)
            self.assertEqual(columns, ["failed", "wip"]
                             if card_id != done_card["id"]
                             else ["done", "wip"])
        # Every lifecycle move also publishes the durable
        # goal.transition topic (wip + terminal per card).
        # Same six publishes on the durable goal.transition topic.
        transitions = self.collect_board_events(topic_queue, expected=6)
        self.assertEqual(
            sorted(e["payload"]["cardId"] for e in transitions),
            sorted([done_card["id"], stopped_card["id"], failed_card["id"]]
                   * 2))

    def test_runner_exception_is_reported_as_failure(self):
        card = self.make_todo("explodes")

        def exploding(card, cancel_event):
            raise RuntimeError("engine blew up")

        scheduler = Scheduler(self.store, exploding, poll_interval=0.01)
        scheduler.start()
        try:
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(card["id"])["column"] == "failed"))
        finally:
            scheduler.stop()
        finished = self.store.get_card(card["id"])
        self.assertEqual(finished["exit_status"], "failed")
        self.assertIn("RuntimeError", finished["error"])


class StopTest(SchedulerTestBase):
    def test_stop_current_cancels_loop_and_scheduler_keeps_running(self):
        card = self.make_todo("slow")
        runner = FakeRunner(["wait"])
        scheduler = Scheduler(self.store, runner, poll_interval=0.01)
        scheduler.start()
        try:
            self.assertTrue(self.wait_for(
                lambda: scheduler.current_card_id == card["id"]
                and runner.calls))
            self.assertTrue(scheduler.stop_current())
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(card["id"])["column"] == "failed"))
            # The scheduler itself is still running.
            self.assertTrue(scheduler.is_running)
        finally:
            scheduler.stop()
        self.assertEqual(self.store.get_card(card["id"])["exit_status"],
                         "stopped")

    def test_stop_cancels_running_loop_and_waits(self):
        card = self.make_todo("slow")
        runner = FakeRunner(["wait"])
        scheduler = Scheduler(self.store, runner, poll_interval=0.01)
        scheduler.start()
        self.assertTrue(self.wait_for(
            lambda: scheduler.current_card_id == card["id"]
            and runner.calls))
        cancel_event = runner.calls[0][1]
        scheduler.stop()
        # stop() returned: the loop observed the cancel and finished.
        self.assertTrue(cancel_event.is_set())
        self.assertFalse(scheduler.is_running)
        self.assertIsNone(scheduler.current_card_id)
        finished = self.store.get_card(card["id"])
        self.assertEqual(finished["column"], "failed")
        self.assertEqual(finished["exit_status"], "stopped")

    def test_stop_without_running_loop_is_safe(self):
        scheduler = Scheduler(self.store, FakeRunner([]))
        scheduler.stop()  # must not raise
        self.assertFalse(scheduler.is_running)

    def test_start_is_idempotent(self):
        scheduler = Scheduler(self.store, FakeRunner([]))
        scheduler.start()
        thread = scheduler._thread
        try:
            scheduler.start()
            self.assertIs(scheduler._thread, thread)
        finally:
            scheduler.stop()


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

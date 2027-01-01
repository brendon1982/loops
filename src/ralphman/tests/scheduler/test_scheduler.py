#!/usr/bin/env python3
"""Unit tests for the in-server scheduler (ralphman/scheduler package).

The loop engine is injected as a fake runner, so no network, no model,
and no subprocesses are involved. Shared harness (``FakeRunner``,
``SchedulerTestBase``) lives in ``scheduler_helpers.py``.

Run with:  python -m unittest ralphman.tests.scheduler.test_scheduler -v
"""

from __future__ import annotations

import sys
import os
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from scheduler_helpers import FakeResult, FakeRunner, SchedulerTestBase  # noqa: E402
import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
from ralphman.scheduler import Scheduler  # noqa: E402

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

    def test_loop_start_and_finish_publish_scheduler_status(self):
        # Two cards, each with one terminal outcome: every card must
        # publish a scheduler_status board event on loop start (after
        # the pick, carrying the picked card id) and on loop finish
        # (after the terminal move and the in-flight marker clear,
        # carrying a cleared currentCardId) so a browser on the board
        # updates its system-status header without a page revisit.
        first = self.make_todo("first", position=1.0)
        second = self.make_todo("second", position=2.0)
        queue_ = self.subscribe_board()
        runner = FakeRunner([FakeResult("complete"), FakeResult("stopped")])
        scheduler = Scheduler(self.store, runner, poll_interval=0.01)
        scheduler.start()
        try:
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(second["id"])["column"]
                == "failed"))
        finally:
            scheduler.stop()
        # Four loop lifecycle transitions -> four scheduler_status
        # publishes (start + finish per card).
        events = self.collect_board_events(queue_, expected=4)
        statuses = [e for e in events if e["type"] == "scheduler_status"]
        self.assertEqual(len(statuses), 4)
        payloads = [e["payload"] for e in statuses]
        # One start publish per card, each naming the picked card.
        starts = [p for p in payloads
                  if p["currentCardId"] in (first["id"], second["id"])]
        self.assertEqual(sorted(p["currentCardId"] for p in starts),
                         sorted([first["id"], second["id"]]))
        # One finish publish per card, each with the in-flight marker
        # cleared.
        finishes = [p for p in payloads if p["currentCardId"] is None]
        self.assertEqual(len(finishes), 2)
        # Every payload carries the fields the board header reads.
        for p in payloads:
            self.assertIn("running", p)
            self.assertIn("halted", p)
            self.assertIn("coordinator", p)
            self.assertFalse(p["coordinator"]["running"])

    def test_runner_exception_is_reported_as_failure(self):
        card = self.make_todo("explodes")

        def exploding(card, cancel_event, force_progress_event=None):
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

    def test_force_progress_current_sets_the_per_run_event(self):
        card = self.make_todo("slow")
        runner = FakeRunner(["wait"])
        scheduler = Scheduler(self.store, runner, poll_interval=0.01)
        scheduler.start()
        try:
            self.assertTrue(self.wait_for(
                lambda: scheduler.current_card_id == card["id"]
                and runner.calls))
            force_progress_event = runner.calls[0][2]
            self.assertTrue(scheduler.force_progress_current())
            self.assertTrue(force_progress_event.is_set())
            # The cancel event is untouched: forcing progress is not
            # a stop. The loop still runs until stopped.
            self.assertFalse(runner.calls[0][1].is_set())
            self.assertTrue(scheduler.is_running)
            self.assertTrue(scheduler.stop_current())
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(card["id"])["column"] == "failed"))
        finally:
            scheduler.stop()

    def test_force_progress_current_without_running_loop(self):
        scheduler = Scheduler(self.store, FakeRunner([]))
        # Not running at all: no per-run event exists to set.
        self.assertFalse(scheduler.force_progress_current())
        scheduler.start()
        try:
            # Running but no loop in flight (nothing to force).
            self.assertTrue(self.wait_for(
                lambda: scheduler.is_running))
            self.assertFalse(scheduler.force_progress_current())
        finally:
            scheduler.stop()

    def test_force_progress_event_is_cleared_after_the_run(self):
        card = self.make_todo("quick")
        runner = FakeRunner([FakeResult("complete")])
        scheduler = Scheduler(self.store, runner, poll_interval=0.01)
        scheduler.start()
        try:
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(card["id"])["column"] == "done"))
        finally:
            scheduler.stop()
        # The per-run event was cleared in the same finally as the
        # cancel event: a second run gets a fresh one.
        self.assertIsNone(scheduler._force_progress_event)

    def test_start_is_idempotent(self):
        scheduler = Scheduler(self.store, FakeRunner([]))
        scheduler.start()
        thread = scheduler._thread
        try:
            scheduler.start()
            self.assertIs(scheduler._thread, thread)
        finally:
            scheduler.stop()


if __name__ == "__main__":
    unittest.main()

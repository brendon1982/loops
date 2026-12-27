#!/usr/bin/env python3
"""Scheduling and eligibility tests for the feature coordinator
(ralphman/coordinator.py): card eligibility rules, the attention/
queue blocks, the FIFO order key, and the scheduler
integration that drives rollups end to end.

Split out of the former ``test_coordinator.py`` (goal: split by area).
Shared fixtures live in ``coordinator_helpers.py``.

Run with:  python -m unittest ralphman.tests.coordinator.test_coordinator_scheduling -v
"""

import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from coordinator_helpers import (  # noqa: E402
    CoordinatorTestBase,
    FakeResult,
    Scheduler,
)


class EligibilityTest(CoordinatorTestBase):
    def test_card_always_carries_a_feature(self):
        # The store requires a feature parent: a card created without
        # an explicit feature_id gets a fresh running feature, and its
        # eligibility follows that feature (running -> eligible).
        card = self.make_card(title="plain")
        self.assertTrue(card["feature_id"])
        feature = self.store.get_feature(card["feature_id"])
        self.assertEqual(feature["status"], "running")
        self.assertTrue(self.coordinator.card_eligible(card))

    def test_feature_scoped_card_eligible_only_when_feature_running(self):
        feature = self.make_feature()
        card = self.make_card(feature["id"])
        self.assertTrue(self.coordinator.card_eligible(card))
        self.store.update_feature(feature["id"], status="draft")
        self.assertFalse(self.coordinator.card_eligible(card))

    def test_archived_feature_never_schedulable_but_never_halts(self):
        # A todo card under an archived feature is never eligible
        # (its feature is not 'running'), and archiving never halts
        # the queue: an archived feature with a stale attention flag
        # is inert, so a live feature's cards stay schedulable.
        archived = self.make_feature(title="archived")
        self.store.archive_feature(archived["id"])
        goal = self.make_card(archived["id"], title="queued goal")
        self.assertFalse(self.coordinator.card_eligible(goal))
        # The pick snapshot agrees: the card is listed but not
        # schedulable, and the queue is not globally blocked.
        snapshot = self.store.todo_pick_snapshot()
        self.assertFalse(snapshot["queue_blocked"])
        by_id = {c["id"]: c for c in snapshot["cards"]}
        self.assertFalse(self.coordinator.card_eligible(by_id[goal["id"]],
                                                        snapshot=snapshot))
        # A stale attention flag on the archived feature stays inert.
        self.store.update_feature(archived["id"], needs_attention=1)
        live = self.make_feature(title="live")
        self.assertTrue(self.coordinator.card_eligible(
            self.make_card(live["id"])))

    def test_unarchive_restores_scheduler_eligibility(self):
        # Unarchive returns the feature to 'draft' (never straight to
        # 'running'), and the normal start path makes it eligible.
        feature = self.make_feature()
        goal = self.make_card(feature["id"], title="held goal")
        self.store.archive_feature(feature["id"])
        self.assertFalse(self.coordinator.card_eligible(goal))
        self.store.unarchive_feature(feature["id"])
        # Draft is not schedulable yet: the explicit start path is.
        self.assertFalse(self.coordinator.card_eligible(goal))
        started = self.coordinator.start_feature(feature["id"])
        self.assertEqual(started["status"], "running")
        self.assertTrue(self.coordinator.card_eligible(goal))

    def test_attention_feature_blocks_the_whole_queue(self):
        self.make_feature(title="blocked", status="attention")
        other = self.make_feature(title="other")
        other_card = self.make_card(other["id"])
        self.assertFalse(self.coordinator.card_eligible(other_card))
        # Every card is feature-scoped (the store requires a feature
        # parent), so the whole-queue block covers every card — there
        # is no unscoped card that stays eligible.
        self.assertFalse(self.coordinator.card_eligible(
            self.make_card(title="plain")))

    def test_needs_attention_flag_blocks_the_whole_queue(self):
        # A failed goal keeps the feature ``running`` but sets
        # the ``needs_attention`` flag; the flag blocks the whole queue
        # (same feature and other features), like the status block.
        feature = self.make_feature()
        self.store.update_feature(feature["id"], needs_attention=1)
        goal = self.make_card(feature["id"])
        self.assertFalse(self.coordinator.card_eligible(goal))
        other = self.make_feature(title="other")
        self.assertFalse(self.coordinator.card_eligible(
            self.make_card(other["id"])))
        # Every card is feature-scoped (the store requires a feature
        # parent), so the flag blocks every card — there is no
        # unscoped card that stays eligible.
        self.assertFalse(self.coordinator.card_eligible(
            self.make_card(title="plain")))

    def test_halt_lifts_when_flag_clears(self):
        # The flag clears automatically once no ``failed`` cards remain
        # (refresh_attention); the halt lifts with it — no manual
        # unblocking action.
        feature = self.make_feature()
        failed = self.make_card(feature["id"], title="failed goal",
                                column="wip")
        self.store.move_card(failed["id"], "failed", reason="scheduler")
        self.store.update_feature(feature["id"], needs_attention=1)
        goal = self.make_card(feature["id"], title="next goal")
        self.assertFalse(self.coordinator.card_eligible(goal))
        # The user resolves the failed card; the refresh clears the
        # flag and the queue unblocks.
        self.store.move_card(failed["id"], "todo", reason="user")
        self.coordinator.refresh_attention()
        self.assertEqual(
            self.store.get_feature(feature["id"])["needs_attention"], 0)
        self.assertTrue(self.coordinator.card_eligible(goal))

    def test_order_key_prefers_older_features_fifo(self):
        old = self.make_feature(title="old", position=1.0)
        new = self.make_feature(title="new", position=2.0)
        old_card = self.make_card(old["id"], title="old card")
        new_card = self.make_card(new["id"], title="new card")
        plain = self.make_card(title="plain")
        self.assertLess(self.coordinator.feature_order_key(old_card),
                        self.coordinator.feature_order_key(new_card))
        # Every card is feature-scoped (the store requires a feature
        # parent), so the key is always (feature_position, card
        # position, card id) — the plain card sorts by its own
        # feature's position, not a 0.0 sentinel.
        plain_feature = self.store.get_feature(plain["feature_id"])
        self.assertEqual(self.coordinator.feature_order_key(plain),
                         (plain_feature["position"], plain["position"],
                          plain["id"]))

    def test_scheduler_picks_older_feature_first(self):
        old = self.make_feature(title="old", position=1.0)
        new = self.make_feature(title="new", position=2.0)
        old_card = self.make_card(old["id"], title="old card")
        new_card = self.make_card(new["id"], title="new card")
        runner_calls = []

        def loop_runner(card, cancel_event, force_progress_event=None):
            runner_calls.append(card["id"])
            return FakeResult("complete")

        scheduler = Scheduler(
            self.store, loop_runner, poll_interval=0.01,
            eligibility=self.coordinator.card_eligible,
            order_key=self.coordinator.feature_order_key)
        scheduler.start()
        try:
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(new_card["id"])["column"]
                == "done"))
            # Wait until both cards are done: the assertion below
            # compares the full call list, so it must not race the
            # scheduler's second loop iteration.
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(old_card["id"])["column"]
                == "done"))
        finally:
            scheduler.stop()
        # The older feature's goal ran first, even though the newer
        # feature's card has the lower board position.
        self.assertEqual(runner_calls, [old_card["id"], new_card["id"]])


    def test_feature_dependency_gate_blocks_until_predecessor_complete(self):
        # A feature whose ``depends_on`` predecessor is not complete
        # holds its goals: the card is ineligible until the predecessor
        # feature completes, then becomes schedulable.
        dep = self.make_feature(title="predecessor")
        feature = self.make_feature(title="dependent")
        goal = self.make_card(feature["id"], title="held goal")
        self.store.add_feature_link(feature["id"], dep["id"], "depends_on")
        self.assertFalse(self.coordinator.card_eligible(goal))
        # Snapshot path: the pick snapshot flags the feature as blocked
        # for every one of its todo cards.
        snapshot = self.store.todo_pick_snapshot()
        by_id = {c["id"]: c for c in snapshot["cards"]}
        self.assertTrue(by_id[goal["id"]]["feature_blocked"])
        self.assertFalse(self.coordinator.card_eligible(by_id[goal["id"]],
                                                        snapshot=snapshot))
        # Completing the predecessor lifts the gate.
        self.store.update_feature(dep["id"], status="complete")
        self.assertTrue(self.coordinator.card_eligible(goal))
        snapshot = self.store.todo_pick_snapshot()
        by_id = {c["id"]: c for c in snapshot["cards"]}
        self.assertFalse(by_id[goal["id"]]["feature_blocked"])
        self.assertTrue(self.coordinator.card_eligible(by_id[goal["id"]],
                                                       snapshot=snapshot))

    def test_vanished_predecessor_feature_stays_blocked(self):
        # A vanished predecessor counts as unmet: the requirement
        # cannot be proven met, mirroring the card-level rule where a
        # deleted dependency card keeps its dependent blocked. (The
        # sanctioned delete_feature path removes the feature's link
        # rows with it, so the vanishing case arises only outside the
        # delete path — seed it directly here.)
        dep = self.make_feature(title="predecessor")
        feature = self.make_feature(title="dependent")
        goal = self.make_card(feature["id"], title="held goal")
        self.store.add_feature_link(feature["id"], dep["id"], "depends_on")
        with self.store._board() as conn:
            conn.execute("DELETE FROM features WHERE id = ?", (dep["id"],))
        snapshot = self.store.todo_pick_snapshot()
        by_id = {c["id"]: c for c in snapshot["cards"]}
        self.assertTrue(by_id[goal["id"]]["feature_blocked"])
        self.assertFalse(self.coordinator.card_eligible(
            by_id[goal["id"]], snapshot=snapshot))

    def test_related_to_link_does_not_gate(self):
        # Only ``depends_on`` gates; ``related_to`` links
        # leave the feature's goals schedulable.
        dep = self.make_feature(title="related")
        feature = self.make_feature(title="dependent")
        goal = self.make_card(feature["id"], title="plain goal")
        self.store.add_feature_link(feature["id"], dep["id"], "related_to")
        self.assertTrue(self.coordinator.card_eligible(goal))


class SchedulerIntegrationTest(CoordinatorTestBase):
    def test_scheduler_hooks_drive_rollup_end_to_end(self):
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="todo")
        scheduler = Scheduler(
            self.store,
            lambda card_arg, cancel_event, force_progress_event=None: FakeResult("complete"),
            poll_interval=0.01,
            eligibility=self.coordinator.card_eligible,
            order_key=self.coordinator.feature_order_key,
            on_card_done=self.coordinator.on_card_done,
            on_card_failed=self.coordinator.on_card_failed)
        scheduler.start()
        try:
            # The goal loop completes; the rollup hook fires inline on
            # the scheduler thread and the feature moves straight to
            # ``complete``.
            self.assertTrue(self.wait_for(
                lambda: self.store.get_feature(feature["id"])["status"]
                == "complete"))
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(card["id"])["column"] == "done"))
        finally:
            scheduler.stop()

    def test_failed_goal_halts_queue_until_flag_clears(self):
        # The first card of a feature fails; the second card of the same
        # feature must NOT start while the ``needs_attention`` flag is
        # set. Once the user resolves the failed card (the flag then
        # clears automatically), the halt lifts and the queue drains.
        feature = self.make_feature()
        card1 = self.make_card(feature["id"], title="first card")
        card2 = self.make_card(feature["id"], title="second card")
        self.start_coordinator()
        calls = []

        def loop_runner(card, cancel_event, force_progress_event=None):
            calls.append(card["id"])
            if card["id"] == card1["id"]:
                return FakeResult("failed", error="boom")
            return FakeResult("complete")

        scheduler = Scheduler(
            self.store, loop_runner, poll_interval=0.01,
            eligibility=self.coordinator.card_eligible,
            order_key=self.coordinator.feature_order_key,
            on_card_done=self.coordinator.on_card_done,
            on_card_failed=self.coordinator.on_card_failed)
        # Event-driven halt gate: the scheduler's own pick decision is
        # observed directly instead of sleeping and hoping. Every pick
        # is recorded; once the halt condition holds (the flag is set),
        # the next pick that observes it sets the event, so the test
        # waits for the actual halt observation instead of a fixed
        # sleep — deterministic under load.
        halt_observed = threading.Event()
        orig_next = scheduler._next_todo_card

        def gated_next_todo_card():
            card = orig_next()
            if (self.store.get_feature(feature["id"])["needs_attention"]
                    and not halt_observed.is_set()):
                halt_observed.set()
            return card

        scheduler._next_todo_card = gated_next_todo_card
        scheduler.start()
        try:
            # The first card fails; the flag is set and the queue halts.
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(card1["id"])["column"]
                == "failed"))
            self.assertTrue(self.wait_for(
                lambda: self.store.get_feature(feature["id"])
                ["needs_attention"] == 1))
            # The second card does not start while the flag is set:
            # wait for the scheduler to actually observe the halt on a
            # pick (event-driven, no sleep), then assert no second
            # card was ever picked.
            self.assertTrue(halt_observed.wait(5.0))
            self.assertEqual(calls, [card1["id"]])
            self.assertEqual(self.store.get_card(card2["id"])["column"],
                             "todo")
            # The user resolves the failed goal: the flag clears and
            # the halt lifts; the queue drains (the second card runs —
            # the resolved card is re-queued at the end of the column,
            # so its lower position wins the FIFO pick).
            self.store.move_card(card1["id"], "todo", reason="user")
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(card2["id"])["column"]
                == "done"))
        finally:
            scheduler.stop()
        # The second card ran only after the halt lifted (the first
        # card first, then the second — the resolved card is re-queued
        # at the end of the column, so its lower position wins the FIFO
        # pick). The
        # resolved card1 may be re-picked after the assertion window;
        # only the first two calls are asserted.
        self.assertEqual(calls[:2], [card1["id"], card2["id"]])


if __name__ == "__main__":
    unittest.main()

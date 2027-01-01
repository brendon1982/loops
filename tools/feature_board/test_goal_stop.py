"""Unit tests for the goal-stop board tool (tools/feature_board/goal_tools.py).

Covers the happy path (a wip card that is the scheduler's current card
stops successfully), the guard sequence (not-wip, unknown goal, missing
goal_id, scheduler not running, no scheduler at all, card not current,
``stop_current()`` refusing), all against a fake scheduler boundary.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.feature_board.goal_tools import goal_stop  # noqa: E402
from tools.feature_board.goal_tools_helpers import (  # noqa: E402
    FakeScheduler,
    GoalToolTestCase,
)


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]



class GoalStopTests(GoalToolTestCase):
    def test_happy_path_stops_current_loop(self):
        goal = self.store.create_card("Running", feature_id=_fid(self.store))
        self.store.move_card(goal["id"], "todo", reason="scheduler")
        self.store.move_card(goal["id"], "wip", reason="scheduler")
        sched = FakeScheduler(current_card_id=goal["id"])
        result = goal_stop(self.store, goal_id=goal["id"], scheduler=sched)
        self.assertIn("Loop stop requested", result)
        self.assertIn(goal["id"], result)
        self.assertEqual(sched.stop_calls, 1)

    def test_not_wip_card_is_error(self):
        goal = self.store.create_card("Backlogged", feature_id=_fid(self.store))
        sched = FakeScheduler(current_card_id=goal["id"])
        result = goal_stop(self.store, goal_id=goal["id"], scheduler=sched)
        self.assertTrue(result.startswith("error:"))
        self.assertIn("Only wip cards can be stopped", result)
        self.assertEqual(sched.stop_calls, 0)

    def test_unknown_goal_is_error(self):
        sched = FakeScheduler()
        result = goal_stop(self.store, goal_id="deadbeef", scheduler=sched)
        self.assertTrue(result.startswith("error:"))
        self.assertIn("deadbeef", result)
        self.assertEqual(sched.stop_calls, 0)

    def test_missing_goal_id_is_error(self):
        result = goal_stop(self.store, goal_id="", scheduler=FakeScheduler())
        self.assertTrue(result.startswith("error:"))
        self.assertIn("goal_id is required", result)

    def test_scheduler_not_running_is_error(self):
        goal = self.store.create_card("Running", feature_id=_fid(self.store))
        self.store.move_card(goal["id"], "todo", reason="scheduler")
        self.store.move_card(goal["id"], "wip", reason="scheduler")
        sched = FakeScheduler(running=False, current_card_id=goal["id"])
        result = goal_stop(self.store, goal_id=goal["id"], scheduler=sched)
        self.assertTrue(result.startswith("error:"))
        self.assertIn("Scheduler is not running", result)
        self.assertEqual(sched.stop_calls, 0)

    def test_no_scheduler_at_all_is_error(self):
        goal = self.store.create_card("Running", feature_id=_fid(self.store))
        self.store.move_card(goal["id"], "todo", reason="scheduler")
        self.store.move_card(goal["id"], "wip", reason="scheduler")
        # scheduler=None resolves through tools.feature_board.scheduler_slot; the
        # test environment has no in-server scheduler, so the guards
        # report "Scheduler is not running." without building one.
        result = goal_stop(self.store, goal_id=goal["id"])
        self.assertTrue(result.startswith("error:"))
        self.assertIn("Scheduler is not running", result)

    def test_canonical_paths_module_scheduler_is_found(self):
        # The scheduler service registers the scheduler on the
        # package-qualified ``ralphman.paths`` module (the resolver
        # reads that canonical module object); the stop guard must
        # find it there rather than refusing while a loop runs.
        import sys
        import tools.feature_board.scheduler_slot as slot
        canonical = sys.modules.get("ralphman.paths")
        if canonical is None:
            import ralphman.paths as canonical  # noqa: F401
        saved = canonical.scheduler
        try:
            canonical.scheduler = FakeScheduler(current_card_id="the-card")
            self.assertIs(slot.resolve_scheduler(), canonical.scheduler)
        finally:
            canonical.scheduler = saved

    def test_card_not_current_is_error(self):
        goal = self.store.create_card("Running", feature_id=_fid(self.store))
        other = self.store.create_card("Other", feature_id=_fid(self.store))
        self.store.move_card(goal["id"], "todo", reason="scheduler")
        self.store.move_card(goal["id"], "wip", reason="scheduler")
        sched = FakeScheduler(current_card_id=other["id"])
        result = goal_stop(self.store, goal_id=goal["id"], scheduler=sched)
        self.assertTrue(result.startswith("error:"))
        self.assertIn("No loop is running for this card", result)
        self.assertEqual(sched.stop_calls, 0)

    def test_stop_current_false_is_error(self):
        goal = self.store.create_card("Running", feature_id=_fid(self.store))
        self.store.move_card(goal["id"], "todo", reason="scheduler")
        self.store.move_card(goal["id"], "wip", reason="scheduler")
        sched = FakeScheduler(current_card_id=goal["id"], stop_result=False)
        result = goal_stop(self.store, goal_id=goal["id"], scheduler=sched)
        self.assertTrue(result.startswith("error:"))
        self.assertIn("No loop is running", result)


if __name__ == "__main__":
    unittest.main()

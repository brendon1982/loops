"""Unit tests for the ``feature_stop`` tool (tools/feature_board/feature_tools.py).

The guard sequence is shared with the board API's stop endpoint through
``tools/feature_board/feature_stop_support.py``; these tests exercise the tool
against a real BoardStore in a temp workspace with a fake scheduler
injected at the boundary (never the production scheduler).

Run with:  python -m unittest tools.feature_board.test_feature_stop -v
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.feature_board.feature_tools import feature_stop  # noqa: E402
from tools.feature_board.goal_tools_helpers import (  # noqa: E402
    FakeScheduler,
    GoalToolTestCase,
)


class FeatureStopTests(GoalToolTestCase):
    def _running_feature(self, title="Running Feature"):
        """A feature with a wip card (the scheduler's current card)."""
        feature = self.store.create_feature(title)
        card = self.store.create_card("Goal", feature_id=feature["id"])
        self.store.move_card(card["id"], "todo", reason="scheduler")
        self.store.move_card(card["id"], "wip", reason="scheduler")
        return feature, card

    def test_happy_path_stops_feature_loop(self):
        feature, card = self._running_feature()
        sched = FakeScheduler(current_card_id=card["id"])
        result = feature_stop(self.store, feature_id=feature["id"],
                              scheduler=sched)
        self.assertIn("Loop stop requested", result)
        self.assertIn(feature["id"], result)
        self.assertIn("Running Feature", result)
        self.assertEqual(sched.stop_calls, 1)

    def test_unknown_feature_is_error(self):
        sched = FakeScheduler()
        result = feature_stop(self.store, feature_id="deadbeef",
                              scheduler=sched)
        self.assertTrue(result.startswith("error:"))
        self.assertIn("deadbeef", result)
        self.assertEqual(sched.stop_calls, 0)

    def test_missing_feature_id_is_error(self):
        result = feature_stop(self.store, feature_id="",
                              scheduler=FakeScheduler())
        self.assertTrue(result.startswith("error:"))
        self.assertIn("feature_id is required", result)

    def test_scheduler_not_running_is_error(self):
        feature, card = self._running_feature()
        sched = FakeScheduler(running=False, current_card_id=card["id"])
        result = feature_stop(self.store, feature_id=feature["id"],
                              scheduler=sched)
        self.assertTrue(result.startswith("error:"))
        self.assertIn("Scheduler is not running", result)
        self.assertEqual(sched.stop_calls, 0)

    def test_no_scheduler_at_all_is_error(self):
        feature, _card = self._running_feature()
        # scheduler=None resolves through ralphman.paths; the test
        # environment has no in-server scheduler, so the guards report
        # "Scheduler is not running." without ever building one.
        result = feature_stop(self.store, feature_id=feature["id"])
        self.assertTrue(result.startswith("error:"))
        self.assertIn("Scheduler is not running", result)

    def test_other_feature_loop_is_error(self):
        feature, _card = self._running_feature("Mine")
        _other, other_card = self._running_feature("Theirs")
        sched = FakeScheduler(current_card_id=other_card["id"])
        result = feature_stop(self.store, feature_id=feature["id"],
                              scheduler=sched)
        self.assertTrue(result.startswith("error:"))
        self.assertIn("No loop is running for this feature", result)
        self.assertEqual(sched.stop_calls, 0)

    def test_no_current_card_is_error(self):
        feature, _card = self._running_feature()
        sched = FakeScheduler(current_card_id=None)
        result = feature_stop(self.store, feature_id=feature["id"],
                              scheduler=sched)
        self.assertTrue(result.startswith("error:"))
        self.assertIn("No loop is running for this feature", result)
        self.assertEqual(sched.stop_calls, 0)

    def test_stop_current_false_is_error(self):
        feature, card = self._running_feature()
        sched = FakeScheduler(current_card_id=card["id"], stop_result=False)
        result = feature_stop(self.store, feature_id=feature["id"],
                              scheduler=sched)
        self.assertTrue(result.startswith("error:"))
        self.assertIn("No loop is running", result)


class FeatureStopRegistryTests(GoalToolTestCase):
    """The tool is dispatchable in the chat registry only."""

    def test_feature_stop_dispatches_through_chat_registry(self):
        feature = self.store.create_feature("Dispatched")
        card = self.store.create_card("Goal", feature_id=feature["id"])
        self.store.move_card(card["id"], "todo", reason="scheduler")
        self.store.move_card(card["id"], "wip", reason="scheduler")
        # The dispatch table calls feature_stop without a scheduler, so
        # the fake is injected at the resolution seam the dispatch path
        # uses.
        import tools.feature_board.feature_tools as feature_tools_mod
        fake = FakeScheduler(current_card_id=card["id"])
        original_resolve = feature_tools_mod._resolve_scheduler
        feature_tools_mod._resolve_scheduler = lambda: fake
        try:
            outcome = self.dispatch("feature_stop",
                                    {"feature_id": feature["id"]})
        finally:
            feature_tools_mod._resolve_scheduler = original_resolve
        self.assertIn("Loop stop requested", outcome.result)
        self.assertEqual(outcome.metadata["tool"], "feature_stop")
        self.assertEqual(fake.stop_calls, 1)

    def test_feature_stop_not_dispatchable_in_loop_registry(self):
        from tools.feature_board.loop_registry_v2 import execute_tool as loop_execute_tool
        outcome = self.dispatch("feature_stop", {}, execute=loop_execute_tool)
        self.assertIn("error: unknown tool", outcome.result)


if __name__ == "__main__":
    unittest.main()

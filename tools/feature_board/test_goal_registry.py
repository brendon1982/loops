"""Registry-level tests for the core goal tools.

Covers the renamed specs' goal vocabulary (no database mentions,
``goal_id`` not ``card_id``) and dispatch through the chat registry:
the happy path for every core tool, the clean rename (old card-scoped
names are unknown), broken-store degradation, and proof that the goal
tools are chat-only (never dispatchable in the loop registry).

Split out of ``test_goal_tools.py`` (same pattern as
``ralphman/tests/chat_engine_helpers.py``); shared fixtures live in
``tools/feature_board/goal_tools_helpers.py``.
"""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.feature_board.goal_tools import goal_create  # noqa: E402
from tools.chat_support.chat_registry import execute_tool  # noqa: E402
from tools.feature_board.loop_registry_v2 import execute_tool as loop_execute_tool  # noqa: E402
from tools.feature_board.goal_tools_helpers import (  # noqa: E402
    FakeScheduler,
    GoalToolTestCase,
)


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]



class SpecTextTests(unittest.TestCase):
    """The renamed specs use goal vocabulary and never mention databases."""

    def _renamed_specs(self):
        from tools.feature_board.goal_tools import GOAL_CORE_TOOL_SPECS
        from tools.feature_board.goal_comment import GOAL_COMMENT_TOOL_SPECS
        from tools.feature_board.goal_link import GOAL_LINK_TOOL_SPECS
        from tools.feature_board.goal_tag import GOAL_TAG_TOOL_SPECS
        from tools.feature_board.goal_watch import GOAL_WATCH_TOOL_SPECS
        from tools.board_insight import TOOL_SPEC_EVENTS
        specs = (GOAL_CORE_TOOL_SPECS + GOAL_COMMENT_TOOL_SPECS
                 + GOAL_LINK_TOOL_SPECS + GOAL_TAG_TOOL_SPECS
                 + GOAL_WATCH_TOOL_SPECS + [TOOL_SPEC_EVENTS])
        return [spec["function"] for spec in specs]

    def test_all_goal_names_present(self):
        names = {spec["name"] for spec in self._renamed_specs()}
        self.assertEqual(names, {
            "goal_list", "goal_read", "goal_create", "goal_update",
            "goal_delete", "goal_move", "goal_stop", "goal_comment",
            "goal_link", "goal_tag", "goal_watch", "goal_events",
        })

    def test_descriptions_use_goal_vocabulary(self):
        for spec in self._renamed_specs():
            with self.subTest(tool=spec["name"]):
                self.assertIn("goal", spec["description"].lower())

    def test_descriptions_have_no_database_mentions(self):
        for spec in self._renamed_specs():
            with self.subTest(tool=spec["name"]):
                self.assertNotIn("database", spec["description"].lower())
                self.assertNotIn("sqlite", spec["description"].lower())

    def test_goal_id_parameter_not_card_id(self):
        for spec in self._renamed_specs():
            with self.subTest(tool=spec["name"]):
                properties = spec["parameters"].get("properties", {})
                self.assertNotIn("card_id", properties)


class RegistryDispatchTests(GoalToolTestCase):
    """The tools are dispatchable through execute_tool()."""

    def test_all_six_dispatch_through_chat_registry(self):
        # goal_create requires a feature parent; dispatch with one.
        feature = self.store.create_feature("Dispatch")
        outcome = self.dispatch("goal_create",
                                {"title": "Dispatched",
                                 "feature_id": feature["id"]})
        self.assertIn("created goal:", outcome.result)
        goal_id = self.store.list_cards()[0]["id"]
        # goal_stop is dispatched with a wip card that is the fake
        # scheduler's current card, so the happy path is exercised.
        wip_goal = self.store.create_card("Running", feature_id=_fid(self.store))
        self.store.move_card(wip_goal["id"], "todo", reason="scheduler")
        self.store.move_card(wip_goal["id"], "wip", reason="scheduler")
        # The dispatch table calls goal_stop without a scheduler, so the
        # fake is injected at the resolution seam the dispatch path uses.
        import tools.feature_board.goal_tools as goal_tools_mod
        fake = FakeScheduler(current_card_id=wip_goal["id"])
        original_resolve = goal_tools_mod._resolve_scheduler
        goal_tools_mod._resolve_scheduler = lambda: fake
        try:
            for name, arguments in (
                ("goal_list", {}),
                ("goal_read", {"goal_id": goal_id}),
                ("goal_update", {"goal_id": goal_id, "title": "Renamed"}),
                ("goal_move", {"goal_id": goal_id, "column": "todo"}),
                ("goal_stop", {"goal_id": wip_goal["id"]}),
                ("goal_delete", {"goal_id": goal_id}),
            ):
                outcome = self.dispatch(name, arguments)
                # goal_read output legitimately contains "error:" as a
                # record field label, so only a leading error prefix
                # counts as failure.
                self.assertFalse(outcome.result.startswith("error:"), name)
                self.assertEqual(outcome.metadata["tool"], name)
        finally:
            goal_tools_mod._resolve_scheduler = original_resolve

    def test_old_board_names_do_not_resolve(self):
        """The rename is clean: the old card-scoped names are unknown."""
        for name in ("board_list", "board_read", "board_create",
                     "board_update", "board_delete", "board_move"):
            outcome = self.dispatch(name, {})
            self.assertIn("error: unknown tool", outcome.result)

    def test_broken_store_degrades_to_error_string(self):
        """A missing/broken store never raises out of the tool."""
        blocker = self.workspace / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")
        bad_path = os.path.join(str(blocker), "board.db")
        for name, arguments in (
            ("goal_list", {}),
            ("goal_read", {"goal_id": "x"}),
            ("goal_create", {"title": "x"}),
            ("goal_update", {"goal_id": "x"}),
            ("goal_delete", {"goal_id": "x"}),
            ("goal_move", {"goal_id": "x", "column": "todo"}),
            ("goal_stop", {"goal_id": "x"}),
        ):
            outcome = execute_tool(
                name, arguments,
                workspace=self.workspace, shell=self.shell,
                shell_kind=self.kind, timeout=30, max_output=8000,
                board_path=bad_path,
            )
            self.assertTrue(outcome.result.startswith("error:"), name)
            self.assertIn("cannot open board database", outcome.result)

    def test_goal_tools_not_dispatchable_in_loop_registry(self):
        for name in ("goal_list", "goal_read", "goal_create",
                     "goal_update", "goal_delete", "goal_move",
                     "goal_stop"):
            outcome = self.dispatch(name, {}, execute=loop_execute_tool)
            self.assertIn("error: unknown tool", outcome.result)


if __name__ == "__main__":
    unittest.main()

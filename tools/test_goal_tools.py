"""Unit tests for the six core goal tools (tools/goal_tools.py).

Covers each tool's happy path, the backlog-only edit rule, unique-title
lookup (zero/multiple/one matches), invalid column and unknown goal
errors, and the broken-store degradation through the registry dispatch.
"""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.db_template import (  # noqa: E402
    BoardToolTemplateMixin,
    ShellDetectionMixin,
)
from tools.goal_tools import (  # noqa: E402
    goal_create,
    goal_delete,
    goal_list,
    goal_move,
    goal_read,
    goal_update,
    read_goal_text,
)
from tools.chat_registry import execute_tool  # noqa: E402
from tools.loop_registry import execute_tool as loop_execute_tool  # noqa: E402


class GoalToolTestCase(BoardToolTemplateMixin, ShellDetectionMixin, unittest.TestCase):
    """Base case: a real BoardStore in a temp workspace."""

    # setUp/tearDown come from the shared template harness
    # (tools/db_template.py): one pre-migrated template per class, one
    # copy per test; shell/kind are detected once per class.

    def dispatch(self, name, arguments, execute=None):
        return (execute or execute_tool)(
            name,
            arguments,
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.kind,
            timeout=30,
            max_output=8000,
            board_path=self.board_path,
        )


class GoalListTests(GoalToolTestCase):
    def test_empty_board_lists_all_columns(self):
        result = goal_list(self.store)
        for column in ("backlog", "todo", "wip", "done", "failed"):
            self.assertIn(f"{column} (0):", result)

    def test_goals_grouped_by_column_in_board_order(self):
        goal_list(self.store)  # noqa: B018 - keep import used
        self.store.create_card("Alpha", column="backlog")
        self.store.create_card("Beta", column="todo")
        self.store.create_card("Gamma", column="wip")
        result = goal_list(self.store)
        self.assertIn("backlog (1):", result)
        self.assertIn("todo (1):", result)
        self.assertIn("wip (1):", result)
        self.assertIn("done (0):", result)
        self.assertIn("failed (0):", result)
        self.assertIn("Alpha", result)
        self.assertIn("Gamma", result)
        # Board order: backlog appears before todo before wip.
        self.assertLess(result.index("backlog"), result.index("todo"))
        self.assertLess(result.index("todo"), result.index("wip"))

    def test_column_filter(self):
        self.store.create_card("Alpha", column="backlog")
        self.store.create_card("Beta", column="todo")
        result = goal_list(self.store, column="todo")
        self.assertIn("Beta", result)
        self.assertNotIn("Alpha", result)
        self.assertNotIn("backlog (", result)

    def test_search_filters_on_title_substring(self):
        self.store.create_card("Fix SSE dedupe")
        self.store.create_card("Fix websocket reconnect")
        self.store.create_card("Unrelated goal")
        result = goal_list(self.store, search="sse")
        self.assertIn("Fix SSE dedupe", result)
        self.assertNotIn("websocket", result)
        self.assertNotIn("Unrelated", result)

    def test_limit_truncates_with_marker(self):
        for index in range(5):
            self.store.create_card(f"Goal {index}")
        result = goal_list(self.store, limit=2)
        self.assertIn("3 more goal(s) not shown", result)

    def test_invalid_column_is_error(self):
        result = goal_list(self.store, column="nowhere")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("invalid column", result)

    def test_bad_limit_is_error(self):
        self.assertTrue(goal_list(self.store, limit=0).startswith("error:"))
        self.assertTrue(goal_list(self.store, limit="x").startswith("error:"))


class GoalReadTests(GoalToolTestCase):
    def test_happy_path_by_goal_id(self):
        goal = self.store.create_card("Alpha", "a description")
        result = goal_read(self.store, goal_id=goal["id"])
        self.assertIn("goal:", result)
        self.assertIn("Alpha", result)
        self.assertIn("a description", result)
        self.assertIn("history", result)
        # Creation records a history row.
        self.assertIn("create", result)

    def test_unique_title_lookup(self):
        goal = self.store.create_card("Unique title")
        result = goal_read(self.store, title="Unique title")
        self.assertIn(goal["id"], result)

    def test_zero_title_matches_is_error(self):
        result = goal_read(self.store, title="Nope")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("no goal with title", result)

    def test_multiple_title_matches_is_error(self):
        self.store.create_card("Dup")
        self.store.create_card("Dup")
        result = goal_read(self.store, title="Dup")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("matches 2 goals", result)

    def test_missing_identifiers_is_error(self):
        result = goal_read(self.store)
        self.assertTrue(result.startswith("error:"))
        self.assertIn("goal_id or title is required", result)

    def test_unknown_goal_id_is_error(self):
        result = goal_read(self.store, goal_id="deadbeef")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("deadbeef", result)

    def test_goal_text_included(self):
        goal = self.store.create_card("Alpha")
        from tools.goal_tools import write_goal_text
        write_goal_text(goal["goal_db"], "Goal title", "Goal body", "Goal prompt")
        result = goal_read(self.store, goal_id=goal["id"])
        self.assertIn("Goal title", result)
        self.assertIn("Goal body", result)
        self.assertIn("Goal prompt", result)

    def test_history_limit_returns_most_recent_rows(self):
        goal = self.store.create_card("Alpha")
        self.store.move_card(goal["id"], "todo", reason="user")
        self.store.move_card(goal["id"], "wip", reason="user")
        result = goal_read(self.store, goal_id=goal["id"], history_limit=1)
        # create + 2 moves = 3 rows; only the most recent one is shown.
        self.assertIn("most recent 1 of 3", result)


class GoalCreateTests(GoalToolTestCase):
    def test_happy_path_defaults_to_backlog(self):
        result = goal_create(self.store, title="New goal")
        self.assertIn("created goal:", result)
        self.assertIn("New goal", result)
        self.assertIn("backlog", result)
        goals = self.store.list_cards()
        self.assertEqual(len(goals), 1)
        self.assertEqual(goals[0]["column"], "backlog")
        # The goal database exists and the goal text was written.
        self.assertTrue(os.path.isfile(goals[0]["goal_db"]))
        text = read_goal_text(goals[0]["goal_db"])
        self.assertEqual(text["title"], "New goal")

    def test_goal_text_fields(self):
        result = goal_create(self.store, title="Goal", goal_title="GT",
                             body="BODY", prompt="PROMPT")
        goal = self.store.list_cards()[0]
        text = read_goal_text(goal["goal_db"])
        self.assertEqual(text, {"title": "GT", "body": "BODY",
                                "prompt": "PROMPT"})
        self.assertIn("BODY", result)

    def test_todo_column_allowed(self):
        goal_create(self.store, title="Queued", column="todo")
        self.assertEqual(self.store.list_cards()[0]["column"], "todo")

    def test_invalid_column_is_error(self):
        result = goal_create(self.store, title="X", column="nowhere")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("invalid column", result)

    def test_empty_title_is_error(self):
        result = goal_create(self.store, title="   ")
        self.assertTrue(result.startswith("error:"))

    def test_position_insert_slot(self):
        self.store.create_card("First")
        self.store.create_card("Third")
        goal_create(self.store, title="Second", position=1.5)
        positions = [c["position"] for c in self.store.list_cards()]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(positions[1], 1.5)

    def test_bad_position_is_error(self):
        result = goal_create(self.store, title="X", position="abc")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("position", result)


class GoalUpdateTests(GoalToolTestCase):
    def test_happy_path_backlog_goal(self):
        goal = self.store.create_card("Old title", "old desc")
        result = goal_update(self.store, goal_id=goal["id"],
                             title="New title", description="new desc")
        self.assertIn("updated goal:", result)
        updated = self.store.get_card(goal["id"])
        self.assertEqual(updated["title"], "New title")
        self.assertEqual(updated["description"], "new desc")

    def test_goal_text_update(self):
        goal = self.store.create_card("Alpha")
        goal_update(self.store, goal_id=goal["id"], body="new body",
                    prompt="new prompt")
        text = read_goal_text(goal["goal_db"])
        self.assertEqual(text["body"], "new body")
        self.assertEqual(text["prompt"], "new prompt")
        # The goal title follows the goal title when only the goal
        # title is edited.
        goal_update(self.store, goal_id=goal["id"], title="Renamed")
        text = read_goal_text(goal["goal_db"])
        self.assertEqual(text["title"], "Renamed")

    def test_backlog_only_edit_rule(self):
        goal = self.store.create_card("Alpha")
        self.store.move_card(goal["id"], "todo", reason="user")
        result = goal_update(self.store, goal_id=goal["id"], title="Nope")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("only backlog goals are editable", result)
        # The goal is unchanged.
        self.assertEqual(self.store.get_card(goal["id"])["title"], "Alpha")

    def test_unknown_goal_is_error(self):
        result = goal_update(self.store, goal_id="deadbeef", title="X")
        self.assertTrue(result.startswith("error:"))

    def test_nothing_to_update_is_error(self):
        goal = self.store.create_card("Alpha")
        result = goal_update(self.store, goal_id=goal["id"])
        self.assertTrue(result.startswith("error:"))
        self.assertIn("nothing to update", result)

    def test_missing_goal_id_is_error(self):
        result = goal_update(self.store, goal_id="")
        self.assertTrue(result.startswith("error:"))


class GoalDeleteTests(GoalToolTestCase):
    def test_happy_path_removes_goal_and_goal_db(self):
        goal = self.store.create_card("Doomed")
        goal_db = goal["goal_db"]
        self.assertTrue(os.path.isfile(goal_db))
        result = goal_delete(self.store, goal_id=goal["id"])
        self.assertIn("deleted goal", result)
        self.assertEqual(self.store.list_cards(), [])
        self.assertFalse(os.path.isfile(goal_db))

    def test_history_rows_survive(self):
        goal = self.store.create_card("Doomed")
        goal_delete(self.store, goal_id=goal["id"])
        history = self.store.card_history(goal["id"])
        self.assertTrue(history)
        self.assertEqual(history[0]["reason"], "create")

    def test_unknown_goal_is_error(self):
        result = goal_delete(self.store, goal_id="deadbeef")
        self.assertTrue(result.startswith("error:"))

    def test_missing_goal_id_is_error(self):
        result = goal_delete(self.store, goal_id="")
        self.assertTrue(result.startswith("error:"))


class GoalMoveTests(GoalToolTestCase):
    def test_happy_path_records_user_reason(self):
        goal = self.store.create_card("Alpha")
        result = goal_move(self.store, goal_id=goal["id"], column="todo")
        self.assertIn("moved goal", result)
        self.assertIn("todo", result)
        self.assertEqual(self.store.get_card(goal["id"])["column"], "todo")
        history = self.store.card_history(goal["id"])
        self.assertEqual(history[-1]["reason"], "user")
        self.assertEqual(history[-1]["from_column"], "backlog")
        self.assertEqual(history[-1]["to_column"], "todo")

    def test_reorder_within_column(self):
        first = self.store.create_card("First")
        self.store.create_card("Second")
        # Slot 5.0 is past the end of the column, so the goal is appended
        # after the last goal (position 2.0 -> 3.0).
        goal_move(self.store, goal_id=first["id"], column="backlog",
                  position=5.0)
        self.assertEqual(self.store.get_card(first["id"])["position"], 3.0)
        # A slot between the two goals inserts at the midpoint between
        # the goal at that slot (2.0) and its predecessor (0.0).
        goal_move(self.store, goal_id=first["id"], column="backlog",
                  position=1.5)
        self.assertEqual(self.store.get_card(first["id"])["position"], 0.75)

    def test_invalid_column_is_error(self):
        goal = self.store.create_card("Alpha")
        result = goal_move(self.store, goal_id=goal["id"], column="nowhere")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("invalid column", result)

    def test_unknown_goal_is_error(self):
        result = goal_move(self.store, goal_id="deadbeef", column="todo")
        self.assertTrue(result.startswith("error:"))

    def test_missing_column_is_error(self):
        goal = self.store.create_card("Alpha")
        result = goal_move(self.store, goal_id=goal["id"], column="")
        self.assertTrue(result.startswith("error:"))


class SpecTextTests(unittest.TestCase):
    """The renamed specs use goal vocabulary and never mention databases."""

    def _renamed_specs(self):
        from tools.goal_tools import GOAL_CORE_TOOL_SPECS
        from tools.goal_comment import GOAL_COMMENT_TOOL_SPECS
        from tools.goal_link import GOAL_LINK_TOOL_SPECS
        from tools.goal_tag import GOAL_TAG_TOOL_SPECS
        from tools.goal_watch import GOAL_WATCH_TOOL_SPECS
        from tools.board_insight import TOOL_SPEC_EVENTS
        specs = (GOAL_CORE_TOOL_SPECS + GOAL_COMMENT_TOOL_SPECS
                 + GOAL_LINK_TOOL_SPECS + GOAL_TAG_TOOL_SPECS
                 + GOAL_WATCH_TOOL_SPECS + [TOOL_SPEC_EVENTS])
        return [spec["function"] for spec in specs]

    def test_all_eleven_goal_names_present(self):
        names = {spec["name"] for spec in self._renamed_specs()}
        self.assertEqual(names, {
            "goal_list", "goal_read", "goal_create", "goal_update",
            "goal_delete", "goal_move", "goal_comment", "goal_link",
            "goal_tag", "goal_watch", "goal_events",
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
        outcome = self.dispatch("goal_create", {"title": "Dispatched"})
        self.assertIn("created goal:", outcome.result)
        goal_id = self.store.list_cards()[0]["id"]
        for name, arguments in (
            ("goal_list", {}),
            ("goal_read", {"goal_id": goal_id}),
            ("goal_update", {"goal_id": goal_id, "title": "Renamed"}),
            ("goal_move", {"goal_id": goal_id, "column": "todo"}),
            ("goal_delete", {"goal_id": goal_id}),
        ):
            outcome = self.dispatch(name, arguments)
            # goal_read output legitimately contains "error:" as a record
            # field label, so only a leading error prefix counts as failure.
            self.assertFalse(outcome.result.startswith("error:"), name)
            self.assertEqual(outcome.metadata["tool"], name)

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
                     "goal_update", "goal_delete", "goal_move"):
            outcome = self.dispatch(name, {}, execute=loop_execute_tool)
            self.assertIn("error: unknown tool", outcome.result)


if __name__ == "__main__":
    unittest.main()
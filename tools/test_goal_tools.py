"""Unit tests for the six core goal tools (tools/goal_tools.py).

Covers each tool's happy path, the backlog-only edit rule, unique-title
lookup (zero/multiple/one matches), invalid column and unknown goal
errors. The stop tool lives in ``test_goal_stop.py`` and the
registry/dispatch tests in ``test_goal_registry.py``; shared fixtures
live in ``tools/goal_tools_helpers.py``.
"""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ralphman.board import resolve_goal_db  # noqa: E402
from tools.test_db import connection as test_connection  # noqa: E402
from tools.goal_tools import (  # noqa: E402
    goal_create,
    goal_delete,
    goal_list,
    goal_move,
    goal_read,
    goal_update,
    read_goal_text,
)
from tools.goal_stop_support import MSG_DELETE_RUNNING_LOOP  # noqa: E402
from tools.goal_tools_helpers import FakeScheduler  # noqa: E402
from tools.goal_tools_helpers import FakeStore  # noqa: E402
from tools.goal_tools_helpers import GoalToolTestCase  # noqa: E402


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]



class GoalListTests(GoalToolTestCase):
    def test_empty_board_lists_all_columns(self):
        result = goal_list(self.store)
        for column in ("backlog", "todo", "wip", "done", "failed"):
            self.assertIn(f"{column} (0):", result)

    def test_goals_grouped_by_column_in_board_order(self):
        goal_list(self.store)  # noqa: B018 - keep import used
        self.store.create_card("Alpha", column="backlog", feature_id=_fid(self.store))
        self.store.create_card("Beta", column="todo", feature_id=_fid(self.store))
        self.store.create_card("Gamma", column="wip", feature_id=_fid(self.store))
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
        self.store.create_card("Alpha", column="backlog", feature_id=_fid(self.store))
        self.store.create_card("Beta", column="todo", feature_id=_fid(self.store))
        result = goal_list(self.store, column="todo")
        self.assertIn("Beta", result)
        self.assertNotIn("Alpha", result)
        self.assertNotIn("backlog (", result)

    def test_search_filters_on_title_substring(self):
        self.store.create_card("Fix SSE dedupe", feature_id=_fid(self.store))
        self.store.create_card("Fix websocket reconnect", feature_id=_fid(self.store))
        self.store.create_card("Unrelated goal", feature_id=_fid(self.store))
        result = goal_list(self.store, search="sse")
        self.assertIn("Fix SSE dedupe", result)
        self.assertNotIn("websocket", result)
        self.assertNotIn("Unrelated", result)

    def test_limit_truncates_with_marker(self):
        for index in range(5):
            self.store.create_card(f"Goal {index}", feature_id=_fid(self.store))
        result = goal_list(self.store, limit=2)
        self.assertIn("3 more goal(s) not shown", result)

    def test_invalid_column_is_error(self):
        result = goal_list(self.store, column="nowhere")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("invalid column", result)

    def test_bad_limit_is_error(self):
        self.assertTrue(goal_list(self.store, limit=0).startswith("error:"))
        self.assertTrue(goal_list(self.store, limit="x").startswith("error:"))


def _goal_db(store, goal):
    """The card's live goal DB path (same resolution goal_read uses)."""
    return resolve_goal_db(goal.get("goal_db"), goal.get("id"))


def _write_iterations(goal_db: str, rows: list[tuple]) -> None:
    """Insert iteration rows ``(number, status, started, finished, steps)``."""
    with test_connection(goal_db) as conn:
        conn.executemany(
            "INSERT INTO iterations "
            "(run_id, number, status, started, finished, steps, tokens) "
            "VALUES ('run-1', ?, ?, ?, ?, ?, NULL)", rows)


class GoalListRunAnnotationTests(GoalToolTestCase):
    """The compact run annotation on goal_list rows for run goals."""

    def test_goal_with_iterations_shows_annotation(self):
        goal = self.store.create_card("Alpha", column="done",
                                      feature_id=_fid(self.store))
        _write_iterations(_goal_db(self.store, goal), [
            (1, "complete", 1.0, 2.0, 40),
            (2, "complete", 2.0, 3.0, 22),
        ])
        result = goal_list(self.store)
        # Total iteration rows across all runs — no ambiguous "run=".
        self.assertIn("2 iters / 62 steps", result)
        self.assertNotIn("run=", result)

    def test_annotation_is_singular_for_one(self):
        goal = self.store.create_card("Alpha", column="done",
                                      feature_id=_fid(self.store))
        _write_iterations(_goal_db(self.store, goal), [
            (1, "complete", 1.0, 2.0, 1),
        ])
        result = goal_list(self.store)
        self.assertIn("1 iter / 1 step", result)
        self.assertNotIn("1 iters", result)
        self.assertNotIn("1 steps", result)

    def test_goal_without_iterations_has_no_annotation(self):
        self.store.create_card("Alpha", column="done",
                               feature_id=_fid(self.store))
        result = goal_list(self.store)
        self.assertIn("Alpha", result)
        self.assertNotIn("iters", result)
        self.assertNotIn("steps", result)

    def test_missing_goal_db_degrades_to_no_annotation(self):
        # A missing file means "never ran": no annotation at all.
        goal = self.store.create_card("Alpha", column="done",
                                      feature_id=_fid(self.store))
        os.remove(_goal_db(self.store, goal))
        result = goal_list(self.store)
        self.assertFalse(result.startswith("error:"))
        self.assertIn("Alpha", result)
        self.assertNotIn("iters", result)

    def test_unreadable_goal_db_annotates_question_mark(self):
        # Distinct from never-ran: the read failed, so the row says so.
        goal = self.store.create_card("Alpha", column="done",
                                      feature_id=_fid(self.store))
        with open(_goal_db(self.store, goal), "wb") as handle:
            handle.write(b"this is not a sqlite database")
        result = goal_list(self.store)
        self.assertFalse(result.startswith("error:"))
        self.assertIn("Alpha", result)
        self.assertIn("run=? iters", result)

    def test_annotation_does_not_mutate_store_cards(self):
        # The marker is passed to the line formatter, never stamped
        # onto the store's card dicts.
        goal = self.store.create_card("Alpha", column="done",
                                      feature_id=_fid(self.store))
        _write_iterations(_goal_db(self.store, goal), [
            (1, "complete", 1.0, 2.0, 5),
        ])
        goal_list(self.store)
        fetched = self.store.get_card(goal["id"])
        self.assertNotIn("_iterations_marker", fetched)

    def test_mixed_board_renders_all_rows_with_annotations(self):
        ran = self.store.create_card("Ran", column="done",
                                     feature_id=_fid(self.store))
        self.store.create_card("Rookie", column="todo",
                               feature_id=_fid(self.store))
        _write_iterations(_goal_db(self.store, ran), [
            (1, "complete", 1.0, 2.0, 5),
        ])
        result = goal_list(self.store)
        self.assertIn("backlog (0):", result)
        self.assertIn("todo (1):", result)
        self.assertIn("done (1):", result)
        self.assertIn("title='Ran'", result)
        self.assertIn("title='Rookie'", result)
        self.assertIn("1 iter / 5 steps", result)


class GoalReadTests(GoalToolTestCase):
    def test_happy_path_by_goal_id(self):
        goal = self.store.create_card("Alpha", "a description", feature_id=_fid(self.store))
        result = goal_read(self.store, goal_id=goal["id"])
        self.assertIn("goal:", result)
        self.assertIn("Alpha", result)
        self.assertIn("a description", result)
        self.assertIn("history", result)
        # Creation records a history row.
        self.assertIn("create", result)

    def test_unique_title_lookup(self):
        goal = self.store.create_card("Unique title", feature_id=_fid(self.store))
        result = goal_read(self.store, title="Unique title")
        self.assertIn(goal["id"], result)

    def test_zero_title_matches_is_error(self):
        result = goal_read(self.store, title="Nope")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("no goal with title", result)

    def test_multiple_title_matches_is_error(self):
        self.store.create_card("Dup", feature_id=_fid(self.store))
        self.store.create_card("Dup", feature_id=_fid(self.store))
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
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        from tools.goal_tools import write_goal_text
        write_goal_text(goal["goal_db"], "Goal title", "Goal body")
        result = goal_read(self.store, goal_id=goal["id"])
        self.assertIn("Goal title", result)
        self.assertIn("Goal body", result)

    def test_history_limit_returns_most_recent_rows(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.move_card(goal["id"], "todo", reason="user")
        self.store.move_card(goal["id"], "wip", reason="user")
        result = goal_read(self.store, goal_id=goal["id"], history_limit=1)
        # create + 2 moves = 3 rows; only the most recent one is shown.
        self.assertIn("most recent 1 of 3", result)


class GoalCreateTests(GoalToolTestCase):
    def test_happy_path_defaults_to_backlog(self):
        result = goal_create(self.store, title="New goal",
                             feature_id=_fid(self.store))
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
                             body="BODY", feature_id=_fid(self.store))
        goal = self.store.list_cards()[0]
        text = read_goal_text(goal["goal_db"])
        self.assertEqual(text, {"title": "GT", "body": "BODY"})
        self.assertIn("BODY", result)

    def test_todo_column_allowed(self):
        goal_create(self.store, title="Queued", column="todo",
                    feature_id=_fid(self.store))
        self.assertEqual(self.store.list_cards()[0]["column"], "todo")

    def test_invalid_column_is_error(self):
        result = goal_create(self.store, title="X", column="nowhere",
                             feature_id=_fid(self.store))
        self.assertTrue(result.startswith("error:"))
        self.assertIn("invalid column", result)

    def test_empty_title_is_error(self):
        result = goal_create(self.store, title="   ")
        self.assertTrue(result.startswith("error:"))

    def test_position_insert_slot(self):
        self.store.create_card("First", feature_id=_fid(self.store))
        self.store.create_card("Third", feature_id=_fid(self.store))
        goal_create(self.store, title="Second", position=1.5,
                    feature_id=_fid(self.store))
        positions = [c["position"] for c in self.store.list_cards()]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(positions[1], 1.5)

    def test_bad_position_is_error(self):
        result = goal_create(self.store, title="X", position="abc",
                             feature_id=_fid(self.store))
        self.assertTrue(result.startswith("error:"))
        self.assertIn("position", result)

    def test_missing_feature_id_is_error(self):
        # feature_id is required: a goal must have a feature parent.
        result = goal_create(self.store, title="Orphan")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("feature_id is required", result)
        self.assertEqual(self.store.list_cards(), [])


class GoalCreateChatIdTests(unittest.TestCase):
    """``goal_create`` forwards its optional ``chat_id`` to the store.

    The fake store records the ``create_card`` keyword arguments; the
    real store's publish path is covered by the board-package tests.
    """

    def _fake_goal_db(self):
        """A temp goal_db path (real goal schema) so the text-write works."""
        from ralphman.migrations import goal_migrations
        path = os.path.join(tempfile.mkdtemp(prefix="goal-db-"), "goal.db")
        self.addCleanup(shutil.rmtree, os.path.dirname(path), ignore_errors=True)
        conn = goal_migrations.migrations.connect(
            path, journal_mode="OFF")
        try:
            goal_migrations.GOAL_SCHEMA.migrate(conn)
        finally:
            conn.close()
        return path

    def test_chat_id_forwarded_to_create_card(self):
        store = FakeStore(card={"id": "card-1", "goal_db": self._fake_goal_db()})
        result = goal_create(store, title="G", feature_id="f-1",
                             chat_id="chat-42")
        self.assertIn("created goal:", result)
        self.assertEqual(store.card_kwargs["chat_id"], "chat-42")

    def test_without_chat_id_none_is_forwarded(self):
        store = FakeStore(card={"id": "card-1", "goal_db": self._fake_goal_db()})
        goal_create(store, title="G", feature_id="f-1")
        self.assertIsNone(store.card_kwargs["chat_id"])

    def test_existing_callers_keep_working(self):
        # Positional and keyword direct calls are unchanged: the new
        # parameter is last and optional.
        store = FakeStore(card={"id": "card-1", "goal_db": self._fake_goal_db()})
        goal_create(store, "G", "desc", feature_id="f-1")
        self.assertEqual(store.card_kwargs["title"], "G")
        self.assertIsNone(store.card_kwargs["chat_id"])


class GoalUpdateTests(GoalToolTestCase):
    def test_happy_path_backlog_goal(self):
        goal = self.store.create_card("Old title", "old desc", feature_id=_fid(self.store))
        result = goal_update(self.store, goal_id=goal["id"],
                             title="New title", description="new desc")
        self.assertIn("updated goal:", result)
        updated = self.store.get_card(goal["id"])
        self.assertEqual(updated["title"], "New title")
        self.assertEqual(updated["description"], "new desc")

    def test_goal_text_update(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        goal_update(self.store, goal_id=goal["id"], body="new body")
        text = read_goal_text(goal["goal_db"])
        self.assertEqual(text["body"], "new body")
        # The goal title follows the goal title when only the goal
        # title is edited.
        goal_update(self.store, goal_id=goal["id"], title="Renamed")
        text = read_goal_text(goal["goal_db"])
        self.assertEqual(text["title"], "Renamed")

    def test_backlog_only_edit_rule(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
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
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_update(self.store, goal_id=goal["id"])
        self.assertTrue(result.startswith("error:"))
        self.assertIn("nothing to update", result)

    def test_missing_goal_id_is_error(self):
        result = goal_update(self.store, goal_id="")
        self.assertTrue(result.startswith("error:"))


class GoalDeleteTests(GoalToolTestCase):
    def test_happy_path_removes_goal_and_goal_db(self):
        goal = self.store.create_card("Doomed", feature_id=_fid(self.store))
        goal_db = goal["goal_db"]
        self.assertTrue(os.path.isfile(goal_db))
        result = goal_delete(self.store, goal_id=goal["id"])
        self.assertIn("deleted goal", result)
        self.assertEqual(self.store.list_cards(), [])
        self.assertFalse(os.path.isfile(goal_db))

    def test_history_rows_survive(self):
        goal = self.store.create_card("Doomed", feature_id=_fid(self.store))
        goal_delete(self.store, goal_id=goal["id"])
        history = self.store.card_history(goal["id"])
        self.assertTrue(history)
        self.assertEqual(history[0]["reason"], "create")

    def test_running_loop_goal_is_refused(self):
        goal = self.store.create_card("Running", feature_id=_fid(self.store))
        self.store.move_card(goal["id"], "todo", reason="scheduler")
        self.store.move_card(goal["id"], "wip", reason="scheduler")
        sched = FakeScheduler(current_card_id=goal["id"])
        result = goal_delete(self.store, goal_id=goal["id"],
                             scheduler=sched)
        self.assertTrue(result.startswith("error:"))
        self.assertEqual(result,
                         "error: %s" % MSG_DELETE_RUNNING_LOOP)
        self.assertIn("goal_stop", result)
        # Zero delete side effects: the card and its goal DB survive.
        self.assertEqual([c["id"] for c in self.store.list_cards()],
                         [goal["id"]])
        self.assertTrue(os.path.isfile(goal["goal_db"]))

    def test_wip_goal_not_current_card_deletes(self):
        goal = self.store.create_card("Stale wip", feature_id=_fid(self.store))
        other = self.store.create_card("Other", feature_id=_fid(self.store))
        self.store.move_card(goal["id"], "todo", reason="scheduler")
        self.store.move_card(goal["id"], "wip", reason="scheduler")
        sched = FakeScheduler(current_card_id=other["id"])
        result = goal_delete(self.store, goal_id=goal["id"],
                             scheduler=sched)
        self.assertIn("deleted goal", result)

    def test_wip_goal_with_stopped_scheduler_deletes(self):
        goal = self.store.create_card("Stale wip", feature_id=_fid(self.store))
        self.store.move_card(goal["id"], "todo", reason="scheduler")
        self.store.move_card(goal["id"], "wip", reason="scheduler")
        sched = FakeScheduler(running=False,
                              current_card_id=goal["id"])
        result = goal_delete(self.store, goal_id=goal["id"],
                             scheduler=sched)
        self.assertIn("deleted goal", result)

    def test_todo_goal_current_card_deletes(self):
        goal = self.store.create_card("Queued", feature_id=_fid(self.store))
        self.store.move_card(goal["id"], "todo", reason="scheduler")
        sched = FakeScheduler(current_card_id=goal["id"])
        result = goal_delete(self.store, goal_id=goal["id"],
                             scheduler=sched)
        self.assertIn("deleted goal", result)

    def test_done_goal_deletes(self):
        goal = self.store.create_card("Finished", feature_id=_fid(self.store))
        for column in ("todo", "wip", "done"):
            self.store.move_card(goal["id"], column, reason="scheduler")
        result = goal_delete(self.store, goal_id=goal["id"],
                             scheduler=FakeScheduler(
                                 current_card_id=goal["id"]))
        self.assertIn("deleted goal", result)

    def test_failed_goal_deletes(self):
        goal = self.store.create_card("Failed", feature_id=_fid(self.store))
        self.store.move_card(goal["id"], "failed", reason="scheduler")
        result = goal_delete(self.store, goal_id=goal["id"],
                             scheduler=FakeScheduler(
                                 current_card_id=goal["id"]))
        self.assertIn("deleted goal", result)

    def test_unknown_goal_is_error(self):
        result = goal_delete(self.store, goal_id="deadbeef")
        self.assertTrue(result.startswith("error:"))

    def test_missing_goal_id_is_error(self):
        result = goal_delete(self.store, goal_id="")
        self.assertTrue(result.startswith("error:"))


class GoalMoveTests(GoalToolTestCase):
    def test_happy_path_records_user_reason(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_move(self.store, goal_id=goal["id"], column="todo")
        self.assertIn("moved goal", result)
        self.assertIn("todo", result)
        self.assertEqual(self.store.get_card(goal["id"])["column"], "todo")
        history = self.store.card_history(goal["id"])
        self.assertEqual(history[-1]["reason"], "user")
        self.assertEqual(history[-1]["from_column"], "backlog")
        self.assertEqual(history[-1]["to_column"], "todo")

    def test_reorder_within_column(self):
        first = self.store.create_card("First", feature_id=_fid(self.store))
        self.store.create_card("Second", feature_id=_fid(self.store))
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
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_move(self.store, goal_id=goal["id"], column="nowhere")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("invalid column", result)

    def test_unknown_goal_is_error(self):
        result = goal_move(self.store, goal_id="deadbeef", column="todo")
        self.assertTrue(result.startswith("error:"))

    def test_missing_column_is_error(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_move(self.store, goal_id=goal["id"], column="")
        self.assertTrue(result.startswith("error:"))

    def test_moving_wip_goal_is_error_and_column_unchanged(self):
        goal = self.store.create_card("Running", feature_id=_fid(self.store))
        self.store.move_card(goal["id"], "todo", reason="scheduler")
        self.store.move_card(goal["id"], "wip", reason="scheduler")
        result = goal_move(self.store, goal_id=goal["id"], column="done")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("wip", result)
        self.assertIn("goal_stop", result)
        # The card must still be in wip: the move was refused.
        self.assertEqual(self.store.get_card(goal["id"])["column"], "wip")


if __name__ == "__main__":
    unittest.main()

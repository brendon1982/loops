"""Tests for the compact run annotation on ``goal_list`` rows.

Covers the ``N iters / M steps`` marker appended to goal rows that
have loop iterations: singular/plural wording, no ambiguous ``run=``
prefix, absence on never-ran goals, and the distinct degrade states —
missing goal DB (reads as never ran) and unreadable goal DB (an
explicit ``run=? iters`` marker). Also guards that the marker is
passed to the line formatter instead of being stamped onto the
store's card dicts.
"""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ralphman.board import resolve_goal_db  # noqa: E402
from tools.support.test_db import connection as test_connection  # noqa: E402
from tools.feature_board.goal_tools import goal_list  # noqa: E402
from tools.feature_board.goal_tools_helpers import GoalToolTestCase  # noqa: E402


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]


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


if __name__ == "__main__":
    unittest.main()

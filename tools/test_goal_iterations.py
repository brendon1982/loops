"""Tests for the goal_read iterations section (tools/goal_support.py).

Covers the ``iterations:`` section of ``goal_read``: per-iteration
lines with steps and timestamps, the totals line, the latest progress
text (with truncation at the cap), and graceful absence for goals
that never ran (empty or missing goal DB).
"""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ralphman.board import resolve_goal_db
from tools.test_db import connection as test_connection
from tools.db_template import BoardToolTemplateMixin  # noqa: E402
from tools.goal_support import (  # noqa: E402
    PROGRESS_TEXT_MAX_LINES,
    read_iterations_summary,
)
from tools.goal_tools import goal_read  # noqa: E402


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]


def _goal_db(store, goal):
    """The card's live goal DB path (same resolution goal_read uses)."""
    return resolve_goal_db(goal.get("goal_db"), goal.get("id"))


def _write_iterations(goal_db: str, rows: list[tuple]) -> None:
    """Insert iteration rows ``(number, status, started, finished, steps)``.

    The store writes iteration rows keyed on ``(run_id, number)`` with
    ``run_id`` stamped per run; these tests insert a single synthetic
    run, which is all the summary read needs.
    """
    with test_connection(goal_db) as conn:
        conn.executemany(
            "INSERT INTO iterations "
            "(run_id, number, status, started, finished, steps, tokens) "
            "VALUES ('run-1', ?, ?, ?, ?, ?, NULL)", rows)


def _write_progress(goal_db: str, text: str,
                    row_id: int = 1, round: int = 1) -> None:
    with test_connection(goal_db) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO progress (id, round, text, updated) "
            "VALUES (?, ?, ?, 0)", (row_id, round, text))


class IterationsSummaryTestCase(BoardToolTemplateMixin, unittest.TestCase):
    """Base case: a real BoardStore in a temp workspace."""


class GoalReadIterationsTests(IterationsSummaryTestCase):
    def test_completed_goal_shows_iterations_section(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        _write_iterations(_goal_db(self.store, goal), [
            (1, "complete", 1000.0, 1090.0, 47),
            (2, "complete", 1100.0, 1210.0, 30),
        ])
        _write_progress(_goal_db(self.store, goal), "did the thing")
        result = goal_read(self.store, goal_id=goal["id"])
        self.assertIn("iterations (2):", result)
        self.assertIn("#1 complete 47 steps", result)
        self.assertIn("#2 complete 30 steps", result)
        self.assertIn("total steps: 77", result)
        self.assertIn("latest progress", result)
        self.assertIn("did the thing", result)

    def test_iteration_timestamps_render(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        # Two epoch timestamps 120 s apart.
        _write_iterations(_goal_db(self.store, goal), [
            (1, "complete", 1798126320.0, 1798126440.0, 5),
        ])
        result = goal_read(self.store, goal_id=goal["id"])
        self.assertIn("#1 complete 5 steps", result)
        self.assertIn("15:32:00 ->", result)

    def test_empty_goal_db_has_no_iterations_section(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_read(self.store, goal_id=goal["id"])
        self.assertFalse(result.startswith("error:"))
        self.assertNotIn("iterations", result)
        self.assertNotIn("latest progress", result)

    def test_missing_goal_db_has_no_iterations_section(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        os.remove(_goal_db(self.store, goal))
        result = goal_read(self.store, goal_id=goal["id"])
        self.assertFalse(result.startswith("error:"))
        self.assertNotIn("iterations", result)

    def test_latest_progress_is_truncated_at_cap(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        goal_db = _goal_db(self.store, goal)
        lines = ["line %d" % i for i in range(PROGRESS_TEXT_MAX_LINES + 20)]
        _write_progress(goal_db, "\n".join(lines))
        result = goal_read(self.store, goal_id=goal["id"])
        self.assertIn("latest progress (truncated", result)
        self.assertIn("line %d" % (PROGRESS_TEXT_MAX_LINES - 1), result)
        self.assertNotIn("line %d" % (PROGRESS_TEXT_MAX_LINES + 19), result)
        self.assertIn("more lines truncated", result)

    def test_summary_reads_latest_round(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        goal_db = _goal_db(self.store, goal)
        _write_iterations(goal_db, [(1, "complete", 1.0, 2.0, 3)])
        _write_progress(goal_db, "old round", row_id=1, round=1)
        _write_progress(goal_db, "new round", row_id=1, round=2)
        summary = read_iterations_summary(goal_db)
        self.assertEqual(summary["progress"], "new round")
        self.assertEqual(len(summary["iterations"]), 1)

    def test_summary_degrades_on_unreadable_db(self):
        summary = read_iterations_summary("C:/nope/missing-goal-db.db")
        self.assertEqual(summary, {"iterations": [], "progress": ""})


if __name__ == "__main__":
    unittest.main()

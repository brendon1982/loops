"""Tests for the goal_read iterations section (tools/feature_board/goal_support.py).

Covers the ``iterations:`` section of ``goal_read``: per-iteration
lines with steps and timestamps (NULL steps as ``-``, in-flight rows
showing ``started``), per-run grouping when retry runs exist, the
totals line, the latest progress text (selection by ``updated``,
truncation only when truncated), and the distinct degrade states:
never ran (no section), missing goal DB (no section), and unreadable
goal DB (an explicit unavailable marker).
"""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ralphman.board import resolve_goal_db
from tools.support.test_db import connection as test_connection
from tools.support.db_template import BoardToolTemplateMixin  # noqa: E402
from tools.feature_board.goal_support import (  # noqa: E402
    PROGRESS_TEXT_MAX_LINES,
    read_iterations_summary,
)
from tools.feature_board.goal_tools import goal_read  # noqa: E402


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]


def _goal_db(store, goal):
    """The card's live goal DB path (same resolution goal_read uses)."""
    return resolve_goal_db(goal.get("goal_db"), goal.get("id"))


def _write_iterations(goal_db: str, rows: list[tuple],
                      run_id: str = "run-1") -> None:
    """Insert iteration rows ``(number, status, started, finished, steps)``.

    The store writes iteration rows keyed on ``(run_id, number)`` with
    ``run_id`` stamped per run; a retry run passes a distinct
    ``run_id`` (which restarts numbering).
    """
    with test_connection(goal_db) as conn:
        conn.executemany(
            "INSERT INTO iterations "
            "(run_id, number, status, started, finished, steps, tokens) "
            "VALUES (?, ?, ?, ?, ?, ?, NULL)",
            [(run_id,) + row for row in rows])


def _write_progress(goal_db: str, text: str, row_id: int = 1, round: int = 1,
                    updated: float = 0.0) -> None:
    with test_connection(goal_db) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO progress (id, round, text, updated) "
            "VALUES (?, ?, ?, ?)", (row_id, round, text, updated))


class IterationsSummaryTestCase(BoardToolTemplateMixin, unittest.TestCase):
    """Base case: a real BoardStore in a temp workspace."""


class GoalReadIterationsTests(IterationsSummaryTestCase):
    def test_completed_goal_shows_iterations_section(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        _write_iterations(_goal_db(self.store, goal), [
            (1, "complete", 1000.0, 1090.0, 47),
            (2, "complete", 1100.0, 1210.0, 30),
        ])
        _write_progress(_goal_db(self.store, goal), "did the thing",
                        updated=946684800.0)
        result = goal_read(self.store, goal_id=goal["id"])
        self.assertIn("iterations (2):", result)
        self.assertIn("#1 complete 47 steps", result)
        self.assertIn("#2 complete 30 steps", result)
        self.assertIn("total steps: 77", result)
        self.assertIn("latest progress", result)
        # The header carries the record's age via its updated stamp
        # (epoch 946684800 = 2000-01-01 00:00:00 UTC).
        self.assertIn("(updated 2000-01-01 00:00:00)", result)
        self.assertIn("did the thing", result)
        # Single run: no per-run grouping noise.
        self.assertNotIn("run=", result)

    def test_null_steps_render_as_dash(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        _write_iterations(_goal_db(self.store, goal), [
            (1, None, 1000.0, None, None),
        ])
        result = goal_read(self.store, goal_id=goal["id"])
        # In-flight (NULL status) and NULL steps: no misleading "0".
        self.assertIn("#1 ? - steps (started", result)
        self.assertNotIn("0 steps", result)

    def test_retry_runs_grouped_per_run(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        _write_iterations(_goal_db(self.store, goal), [
            (1, "complete", 1000.0, 1010.0, 5),
        ])
        _write_iterations(_goal_db(self.store, goal), [
            (1, "complete", 2000.0, 2010.0, 7),
            (2, "complete", 2020.0, 2030.0, 8),
        ], run_id="run-2")
        result = goal_read(self.store, goal_id=goal["id"])
        self.assertIn("iterations (3):", result)
        # The grouping headers explain the duplicate #1 lines.
        self.assertIn("run=run-1 (numbering restarts each run):", result)
        self.assertIn("run=run-2 (numbering restarts each run):", result)
        self.assertIn("#1 complete 5 steps", result)
        self.assertIn("#1 complete 7 steps", result)
        self.assertIn("total steps: 20", result)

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
        # A missing file means "never ran": no section at all.
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        os.remove(_goal_db(self.store, goal))
        result = goal_read(self.store, goal_id=goal["id"])
        self.assertFalse(result.startswith("error:"))
        self.assertNotIn("iterations", result)

    def test_unreadable_goal_db_renders_unavailable_marker(self):
        # A file that is not a SQLite DB: distinct from never-ran —
        # the read failed, so the marker says so.
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        with open(_goal_db(self.store, goal), "wb") as handle:
            handle.write(b"this is not a sqlite database")
        result = goal_read(self.store, goal_id=goal["id"])
        self.assertFalse(result.startswith("error:"))
        self.assertIn("iterations: (unavailable", result)
        self.assertIn("goal DB unreadable", result)

    def test_db_missing_iterations_table_renders_unavailable_marker(self):
        # The DB connects fine but the iterations table is gone: the
        # query failure is also an unavailable marker, not silence.
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        goal_db = _goal_db(self.store, goal)
        with test_connection(goal_db) as conn:
            conn.execute("DROP TABLE iterations")
            conn.commit()
        result = goal_read(self.store, goal_id=goal["id"])
        self.assertFalse(result.startswith("error:"))
        self.assertIn("iterations: (unavailable", result)

    def test_latest_progress_is_truncated_at_cap(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        goal_db = _goal_db(self.store, goal)
        lines = ["line %d" % i for i in range(PROGRESS_TEXT_MAX_LINES + 20)]
        _write_progress(goal_db, "\n".join(lines))
        result = goal_read(self.store, goal_id=goal["id"])
        self.assertIn(
            "latest progress (truncated, %d of %d lines)"
            % (PROGRESS_TEXT_MAX_LINES, PROGRESS_TEXT_MAX_LINES + 20),
            result)
        self.assertIn("line %d" % (PROGRESS_TEXT_MAX_LINES - 1), result)
        self.assertNotIn("line %d" % (PROGRESS_TEXT_MAX_LINES + 19), result)
        self.assertIn("more lines truncated", result)

    def test_short_progress_header_is_not_truncated(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        _write_progress(_goal_db(self.store, goal), "one\ntwo\nthree")
        result = goal_read(self.store, goal_id=goal["id"])
        # Nothing was truncated: the plain line-count header appears.
        self.assertIn("latest progress (3 lines)", result)
        self.assertNotIn("truncated", result)

    def test_summary_selects_latest_updated_record(self):
        # ``updated`` decides, not ``round``: a later-written round-1
        # review note (the production writer appends to the default
        # round) must win over an older round-2 record.
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        goal_db = _goal_db(self.store, goal)
        _write_iterations(goal_db, [(1, "complete", 1.0, 2.0, 3)])
        _write_progress(goal_db, "round 2 record", row_id=1, round=2,
                        updated=100.0)
        _write_progress(goal_db, "round 1 note", row_id=1, round=1,
                        updated=200.0)
        summary = read_iterations_summary(goal_db)
        self.assertEqual(summary["progress"], "round 1 note")
        self.assertEqual(len(summary["iterations"]), 1)

    def test_summary_selects_latest_updated_other_direction(self):
        # The reverse ordering: the round-2 record written later wins.
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        goal_db = _goal_db(self.store, goal)
        _write_iterations(goal_db, [(1, "complete", 1.0, 2.0, 3)])
        _write_progress(goal_db, "round 1 note", row_id=1, round=1,
                        updated=100.0)
        _write_progress(goal_db, "round 2 record", row_id=1, round=2,
                        updated=200.0)
        summary = read_iterations_summary(goal_db)
        self.assertEqual(summary["progress"], "round 2 record")

    def test_summary_missing_db_is_empty_without_error(self):
        # Never ran: an empty summary with no error marker.
        summary = read_iterations_summary("C:/nope/missing-goal-db.db")
        self.assertEqual(summary, {"iterations": [], "progress": "",
                                   "progress_updated": None,
                                   "error": None})

    def test_summary_unreadable_db_is_marked_unavailable(self):
        # An existing file that is not a SQLite DB: distinct marker.
        # The path lives in a temp dir torn down after the test: the
        # failed connect can leave a lock behind on Windows, which
        # would block a per-file remove.
        temp_dir = tempfile.mkdtemp()
        path = os.path.join(temp_dir, "junk.db")
        self.addCleanup(shutil.rmtree, temp_dir, ignore_errors=True)
        with open(path, "wb") as stream:
            stream.write(b"not a database")
        summary = read_iterations_summary(path)
        self.assertEqual(summary["iterations"], [])
        self.assertEqual(summary["error"], "unavailable")


if __name__ == "__main__":
    unittest.main()

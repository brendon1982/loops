#!/usr/bin/env python3
"""Step-up tests for the goal schema's ``run_id`` backfill migrations.

Split out of the goal schema step-up tests (goal: split by area).
These are the real proof for the run-attribution backfill: a goal
database stamped at the pre-run_id version is upgraded with known
multi-run event streams, and every ``events.run_id`` /
``iterations.run_id`` assignment is asserted against the derivation
the engine implies (the loop resets ``iteration`` at the start of
every run, so each run's events begin with an ``iteration == 1``
row; ``seq`` is monotonic within a goal database).

Run with:  python -m unittest ralphman.tests.board.test_board_migrations_goal_run_backfill -v
"""

import unittest

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The tree root hosts the shared helper modules; the per-file
# discover run only puts this subfolder on sys.path.
from board_migrations_helpers import (  # noqa: F401
    BoardMigrationsTestCase,
    migrations,
    board_migrations,
    _columns,
)


def _insert_event(conn, iteration, kind, created=1.0):
    conn.execute(
        "INSERT INTO events (iteration, kind, created) VALUES (?, ?, ?)",
        (iteration, kind, created))


def _run_ids(conn, table="events"):
    return [r[0] for r in conn.execute(
        "SELECT run_id FROM %s ORDER BY %s" % (table, "seq" if table == "events" else "number"))]


class GoalRunBackfillTests(BoardMigrationsTestCase):
    tmp_prefix = "ralphman-goal-run-mig-test-"
    db_name = "goal-run.db"

    def _stamp_at_seven(self, conn, schema):
        """Create a goal DB at the pre-run_id version (7)."""
        partial = migrations.Schema("goal", schema.migrations[:7])
        partial.migrate(conn)
        self.assertEqual(schema.current_version(conn), 7)

    def test_multi_run_stream_backfill(self):
        """Every event's run_id matches the iteration-1-boundary derivation."""
        schema = board_migrations.GOAL_SCHEMA
        conn = self._connect()
        try:
            self._stamp_at_seven(conn, schema)
            # Two runs: run 1 has iterations 1-3, run 2 restarts at 1.
            for iteration, kind in [(1, "start"), (2, "tool"), (3, "finish"),
                                    (1, "start"), (2, "tool")]:
                _insert_event(conn, iteration, kind)
            conn.commit()

            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 11)
            self.assertIn("run_id", _columns(conn, "events"))
            self.assertEqual(_run_ids(conn),
                             ["run-1", "run-1", "run-1", "run-2", "run-2"])
        finally:
            conn.close()

    def test_single_run_stream_gets_one_run_id(self):
        schema = board_migrations.GOAL_SCHEMA
        conn = self._connect()
        try:
            self._stamp_at_seven(conn, schema)
            for iteration in (1, 2, 3, 4):
                _insert_event(conn, iteration, "tool")
            conn.commit()

            schema.migrate(conn)
            self.assertEqual(_run_ids(conn),
                             ["run-1", "run-1", "run-1", "run-1"])
        finally:
            conn.close()

    def test_leading_pre_iteration_event_stays_null(self):
        """Events before the first iteration-1 row cannot be attributed.

        NULL is the legacy/unattributed marker: a leading event (an
        iteration number never 1) precedes any run boundary, so the
        derivation leaves it NULL rather than guessing a run.
        """
        schema = board_migrations.GOAL_SCHEMA
        conn = self._connect()
        try:
            self._stamp_at_seven(conn, schema)
            _insert_event(conn, None, "session_start")  # legacy shape
            _insert_event(conn, 1, "start")
            _insert_event(conn, 2, "tool")
            conn.commit()

            schema.migrate(conn)
            self.assertEqual(_run_ids(conn), [None, "run-1", "run-1"])
        finally:
            conn.close()

    def test_iterations_attributed_to_last_run_observing_number(self):
        """Iterations rows keep the run that most recently wrote them.

        The legacy sink (pre run-keying) wrote iteration rows with
        INSERT OR REPLACE keyed on the iteration number, so a fixture
        DB stamped at v7 can only hold one row per number — the last
        run to write it. The backfill attributes each row via the
        events' run_id for that iteration number; a number no event
        carries stays NULL. (The sink now keys rows on
        ``(run_id, number)`` — see migration 10.)
        """
        schema = board_migrations.GOAL_SCHEMA
        conn = self._connect()
        try:
            self._stamp_at_seven(conn, schema)
            # Run 1: iterations 1 and 2. Run 2: redoes iteration 1,
            # then iteration 2 (overwriting run 1's rows), then 3.
            for iteration, status in [(1, "complete"), (2, "complete")]:
                conn.execute(
                    "INSERT INTO iterations (number, status, started) "
                    "VALUES (?, ?, ?)", (iteration, status, 1.0))
            for iteration, kind in [(1, "start"), (2, "tool"), (3, "finish")]:
                _insert_event(conn, iteration, kind)
            # A retry overwrites the rows the sink would have replaced.
            conn.execute(
                "INSERT OR REPLACE INTO iterations (number, status, started) "
                "VALUES (1, 'complete', 2.0)")
            conn.execute(
                "INSERT OR REPLACE INTO iterations (number, status, started) "
                "VALUES (2, 'complete', 2.0)")
            for iteration, kind in [(1, "start"), (2, "tool"),
                                    (3, "finish")]:
                _insert_event(conn, iteration, kind)
            conn.execute(
                "INSERT INTO iterations (number, status, started) "
                "VALUES (3, 'complete', 2.0)")
            # An orphan row (number no event carries) — undeterminable.
            conn.execute(
                "INSERT INTO iterations (number, status, started) "
                "VALUES (9, 'complete', 0.5)")
            conn.commit()

            schema.migrate(conn)
            got = list(conn.execute(
                "SELECT number, run_id FROM iterations ORDER BY number"))
            self.assertEqual(got, [(1, "run-2"), (2, "run-2"),
                                   (3, "run-2"), (9, None)])
        finally:
            conn.close()

    def test_fresh_database_has_run_id_columns(self):
        schema = board_migrations.GOAL_SCHEMA
        conn = self._connect()
        try:
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 11)
            self.assertIn("run_id", _columns(conn, "events"))
            self.assertIn("run_id", _columns(conn, "iterations"))
        finally:
            conn.close()

    def test_step_up_from_nine_preserves_rows_and_rekeys(self):
        """A v9 database upgrades to the composite key losslessly.

        Migration 10 rebuilds ``iterations`` with
        ``PRIMARY KEY (run_id, number)``: existing rows must survive
        the rebuild, and after the upgrade two rows sharing one
        iteration number (distinct run_ids — a retry) can coexist,
        which the old ``number``-only primary key forbade.
        """
        schema = board_migrations.GOAL_SCHEMA
        conn = self._connect()
        try:
            partial = migrations.Schema("goal", schema.migrations[:9])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn), 9)
            # Pre-upgrade rows: attributed and unattributed (NULL).
            conn.execute(
                "INSERT INTO iterations (number, status, started, run_id) "
                "VALUES (1, 'complete', 1.0, 'run-1')")
            conn.execute(
                "INSERT INTO iterations (number, status, started) "
                "VALUES (2, 'complete', 1.0)")
            conn.commit()

            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 11)
            got = list(conn.execute(
                "SELECT run_id, number, status FROM iterations "
                "ORDER BY number"))
            self.assertEqual(got, [("run-1", 1, "complete"),
                                   (None, 2, "complete")])

            # A retry's row for an existing number now coexists.
            conn.execute(
                "INSERT INTO iterations (run_id, number, status, started) "
                "VALUES ('run-2', 1, 'complete', 2.0)")
            conn.commit()
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM iterations").fetchone()[0],
                3)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()

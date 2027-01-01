#!/usr/bin/env python3
"""Step-up tests for the goal schema (ralphman/board_migrations.py).

Split out of the former ``test_board_migrations.py`` (goal: split by
area). Follows the pattern in test_migrations.py: fresh databases run
all migrations from 0; older versions are simulated and stepped up.
The shared harness lives in ``board_migrations_helpers.py``.

Run with:  python -m unittest ralphman.tests.board.test_board_migrations_goal_upgrade -v
"""

import sqlite3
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
    _tables,
    _columns,
)


class GoalSchemaTests(BoardMigrationsTestCase):
    tmp_prefix = "ralphman-goal-mig-test-"
    db_name = "goal-x.db"

    def test_fresh_database_runs_all_migrations(self):
        schema = board_migrations.GOAL_SCHEMA
        conn = self._connect()
        try:
            self.assertEqual(schema.current_version(conn), 0)
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 11)
            self.assertEqual(_tables(conn),
                             ["events", "exported", "goal", "iterations",
                              "progress"])
            self.assertEqual(_columns(conn, "goal"),
                             ["id", "title", "body"])
            # run_id comes first: migration 10 rebuilds the table keyed
            # PRIMARY KEY (run_id, number).
            self.assertEqual(_columns(conn, "iterations"), [
                "run_id", "number", "status", "started", "finished",
                "steps", "tokens"])
            self.assertEqual(_columns(conn, "events"), [
                "seq", "iteration", "kind", "step", "payload", "created",
                "run_id"])
            self.assertEqual(_columns(conn, "exported"), ["id", "last_seq"])
            self.assertEqual(_columns(conn, "progress"),
                             ["id", "text", "updated"])
        finally:
            conn.close()

    def test_step_up_from_version_4(self):
        """A database at v4 (pre-progress) steps up and gains the table."""
        schema = board_migrations.GOAL_SCHEMA
        conn = self._connect()
        try:
            # Simulate an older version: apply only migrations 1-4.
            partial = migrations.Schema("goal", schema.migrations[:4])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn), 4)
            self.assertNotIn("progress", _tables(conn))

            # Step up with the full schema: the pending migrations run.
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 11)
            self.assertIn("progress", _tables(conn))
            self.assertEqual(_columns(conn, "progress"),
                             ["id", "text", "updated"])
            # The table is usable: the single-row progress record.
            conn.execute(
                "INSERT INTO progress (id, text, updated) "
                "VALUES (1, 'did the thing', 1.0)")
            row = conn.execute(
                "SELECT text FROM progress WHERE id = 1").fetchone()
            self.assertEqual(row[0], "did the thing")
        finally:
            conn.close()

    def test_step_up_from_version_5_drops_prompt_column(self):
        """A database at v5 (goal still has prompt) steps up to v6."""
        schema = board_migrations.GOAL_SCHEMA
        conn = self._connect()
        try:
            # Simulate an older version: apply only migrations 1-5.
            partial = migrations.Schema("goal", schema.migrations[:5])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn), 5)
            self.assertIn("prompt", _columns(conn, "goal"))

            # Step up with the full schema: migration 6 drops the column.
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 11)
            self.assertEqual(_columns(conn, "goal"),
                             ["id", "title", "body"])
            # The table is still usable after the drop.
            conn.execute(
                "INSERT INTO goal (id, title, body) "
                "VALUES (1, 't', 'b')")
            row = conn.execute(
                "SELECT title, body FROM goal WHERE id = 1").fetchone()
            self.assertEqual(row, ("t", "b"))
        finally:
            conn.close()

    def test_step_up_is_idempotent_at_latest(self):
        schema = board_migrations.GOAL_SCHEMA
        conn = self._connect()
        try:
            schema.migrate(conn)
            version = schema.current_version(conn)
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), version)
        finally:
            conn.close()

    def test_step_up_from_version_6_adds_round_column(self):
        """A database at v6 (pre-round) steps up to v7 — the round dimension.

        Migration 7 rebuilds the progress table as
        ``progress(id, round, text, updated)`` with the composite
        key: the step-up is lossless — an existing single-row record
        keeps its text and reads back identically (its round defaults
        to 1). Migration 11 later drops the dimension again; the
        end-to-end v6 → v11 path is covered by
        ``test_step_up_from_version_10_drops_round_column`` (the v7
        state) and the fresh-DB test.
        """
        schema = board_migrations.GOAL_SCHEMA
        conn = self._connect()
        try:
            # Simulate an older version: apply only migrations 1-6.
            partial = migrations.Schema("goal", schema.migrations[:6])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn), 6)
            self.assertNotIn("round", _columns(conn, "progress"))
            # An existing single-row record, as pre-migration databases
            # hold it.
            conn.execute(
                "INSERT INTO progress (id, text, updated) "
                "VALUES (1, 'did the thing', 1.0)")
            conn.commit()

            # Step up to v7 only: the round-column migration runs.
            migrations.Schema("goal", schema.migrations[:7]).migrate(conn)
            self.assertEqual(schema.current_version(conn), 7)
            self.assertEqual(_columns(conn, "progress"),
                             ["id", "round", "text", "updated"])
            # The existing row is lossless: same text, round defaults
            # to 1.
            row = conn.execute(
                "SELECT round, text, updated FROM progress "
                "WHERE id = 1").fetchone()
            self.assertEqual(row, (1, "did the thing", 1.0))
            # The (id, round) uniqueness is in place: a second round
            # lands in its own row, and a duplicate (id, round) fails.
            conn.execute(
                "INSERT INTO progress (id, round, text, updated) "
                "VALUES (1, 2, 'round two', 2.0)")
            conn.commit()
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO progress (id, round, text, updated) "
                    "VALUES (1, 1, 'dup', 3.0)")
                conn.commit()
        finally:
            conn.close()

    def test_step_up_from_version_6_end_to_end_drops_round_again(self):
        """A v6 database that runs the full chain ends where it started.

        Migrations 7 and 11 sandwich the round dimension: a v6
        database (pre-round) that steps up to the latest version has
        its round column added and later dropped again — the record
        ends as ``progress(id, text, updated)`` with the original text
        and ``updated`` intact.
        """
        schema = board_migrations.GOAL_SCHEMA
        conn = self._connect()
        try:
            partial = migrations.Schema("goal", schema.migrations[:6])
            partial.migrate(conn)
            conn.execute(
                "INSERT INTO progress (id, text, updated) "
                "VALUES (1, 'did the thing', 1.0)")
            conn.commit()

            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 11)
            self.assertEqual(_columns(conn, "progress"),
                             ["id", "text", "updated"])
            row = conn.execute(
                "SELECT id, text, updated FROM progress "
                "WHERE id = 1").fetchone()
            self.assertEqual(row, (1, "did the thing", 1.0))
        finally:
            conn.close()

    def test_step_up_from_version_10_drops_round_column(self):
        """A database at v10 (progress with a round column) steps up to v11.

        The progress record drops the round dimension: the table is
        rebuilt as ``progress(id, text, updated)`` with ``id`` alone
        as the primary key. The step-up is lossless for the
        production shape (a lone round-1 row keeps its text and
        ``updated`` verbatim); a stray extra-round row is folded into
        the round-1 text under a ``## Round N`` header, never dropped.
        """
        schema = board_migrations.GOAL_SCHEMA
        conn = self._connect()
        try:
            # Simulate an older version: apply only migrations 1-10.
            partial = migrations.Schema("goal", schema.migrations[:10])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn), 10)
            self.assertIn("round", _columns(conn, "progress"))
            # The production shape: a lone round-1 record; plus a
            # stray extra-round row the fold must preserve.
            conn.execute(
                "INSERT INTO progress (id, round, text, updated) "
                "VALUES (1, 1, 'did the thing', 1.0)")
            conn.execute(
                "INSERT INTO progress (id, round, text, updated) "
                "VALUES (1, 2, 'stray round two', 2.0)")
            conn.commit()

            # Step up with the full schema: migration 11 drops the column.
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 11)
            self.assertEqual(_columns(conn, "progress"),
                             ["id", "text", "updated"])
            row = conn.execute(
                "SELECT text, updated FROM progress WHERE id = 1").fetchone()
            self.assertEqual(row,
                             ("did the thing\n\n## Round 2\n\n"
                              "stray round two", 2.0))
            # ``id`` alone is the primary key again: a second row with
            # the same id fails, and the store's shape works.
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO progress (id, text, updated) "
                    "VALUES (1, 'dup', 3.0)")
                conn.commit()
        finally:
            conn.close()

    def test_step_up_from_version_10_lossless_for_lone_round1(self):
        """The production shape: a lone round-1 row survives byte-verbatim."""
        schema = board_migrations.GOAL_SCHEMA
        conn = self._connect()
        try:
            partial = migrations.Schema("goal", schema.migrations[:10])
            partial.migrate(conn)
            conn.execute(
                "INSERT INTO progress (id, round, text, updated) "
                "VALUES (1, 1, 'did the thing', 1.0)")
            conn.commit()

            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 11)
            self.assertEqual(_columns(conn, "progress"),
                             ["id", "text", "updated"])
            row = conn.execute(
                "SELECT id, text, updated FROM progress "
                "WHERE id = 1").fetchone()
            self.assertEqual(row, (1, "did the thing", 1.0))
        finally:
            conn.close()

    def test_events_seq_is_autoincrement(self):
        schema = board_migrations.GOAL_SCHEMA
        conn = self._connect()
        try:
            schema.migrate(conn)
            conn.execute("INSERT INTO events (kind) VALUES ('a')")
            conn.execute("INSERT INTO events (kind) VALUES ('b')")
            seqs = [r[0] for r in conn.execute(
                "SELECT seq FROM events ORDER BY seq")]
            self.assertEqual(seqs, [1, 2])
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()

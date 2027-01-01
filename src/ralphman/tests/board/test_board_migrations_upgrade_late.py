#!/usr/bin/env python3
"""Step-up tests for the later board schema eras (v10-v12) and the
whole-schema invariants (idempotent migrate, fresh == step-up) for
ralphman/board_migrations.py.

Split out of the former ``test_board_migrations.py`` (goal: split by
area; the early-era step-ups live in ``test_board_migrations_upgrade.py``).
The shared harness lives in ``board_migrations_helpers.py``.

Run with:  python -m unittest ralphman.tests.board.test_board_migrations_upgrade_late -v
"""

import os
import sqlite3
import unittest

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The tree root hosts the shared helper modules; the per-file
# discover run only puts this subfolder on sys.path.
from board_migrations_helpers import (  # noqa: F401
    BoardMigrationsTestCase,
    migrations,
    board_migrations,
    _user_version,
    _tables,
    _columns,
    _indexes,
)

from ralphman.migrations.board_schema_migrations import (  # noqa: E402
    UNFILED_FEATURE_TITLE,
)


class BoardSchemaLateTests(BoardMigrationsTestCase):
    def test_step_up_from_version_10(self):
        """A database at v10 (pre-pipeline) steps up: the pipeline
        tables are created mid-migration (migration 11) and dropped
        again by the retired-pipeline drop (migration 23), so the
        fully migrated database never carries them — with existing
        card data untouched."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            # Simulate an older version: apply only migrations 1-10.
            partial = migrations.Schema("board", schema.migrations[:10])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn), 10)
            self.assertNotIn("pipeline_runs", _tables(conn))
            self.assertNotIn("pipeline_steps", _tables(conn))
            self.assertNotIn("pipeline_events", _tables(conn))
            self.assertNotIn("goal_proposals", _tables(conn))
            # Existing data survives the step-up untouched.
            conn.execute(
                "INSERT INTO cards (id, title, description, column, "
                "position, created, updated) "
                "VALUES ('c1', 'Old card', '', 'todo', 1.0, 1.0, 1.0)")

            # Step up partway (through migration 11): the pipeline
            # tables exist and are usable (a run, a step, an event,
            # and a proposal round-trip; the proposal status CHECK
            # rejects unknown statuses).
            through_eleven = migrations.Schema(
                "board", schema.migrations[:11])
            through_eleven.migrate(conn)
            self.assertEqual(through_eleven.current_version(conn), 11)
            self.assertIn("pipeline_runs", _tables(conn))
            self.assertIn("pipeline_steps", _tables(conn))
            self.assertIn("pipeline_events", _tables(conn))
            self.assertIn("goal_proposals", _tables(conn))
            conn.execute(
                "INSERT INTO pipeline_runs (feature_id, round, status, "
                "started) VALUES ('f1', 1, 'running', 1.0)")
            run_id = conn.execute(
                "SELECT id FROM pipeline_runs WHERE feature_id = 'f1'").\
                fetchone()[0]
            conn.execute(
                "INSERT INTO pipeline_steps (run_id, name, system_prompt) "
                "VALUES (?, 'architecture', 'review it')", (run_id,))
            step_id = conn.execute(
                "SELECT id FROM pipeline_steps WHERE run_id = ?",
                (run_id,)).fetchone()[0]
            conn.execute(
                "INSERT INTO pipeline_events (run_id, step_id, iteration, "
                "kind, step, payload, created) "
                "VALUES (?, ?, 1, 'model_message', 1, '{}', 1.0)",
                (run_id, step_id))
            conn.execute(
                "INSERT INTO goal_proposals (feature_id, run_id, title, "
                "created) VALUES ('f1', ?, 'New goal', 1.0)", (run_id,))
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO goal_proposals (feature_id, run_id, "
                    "title, status, created) "
                    "VALUES ('f1', ?, 'Bad', 'nope', 1.0)", (run_id,))

            # Step up the rest: the drop migration (23) removes the
            # tables and their indexes, seeded rows included.
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 29)
            for dead in ("pipeline_runs", "pipeline_steps",
                         "pipeline_events", "goal_proposals"):
                self.assertNotIn(dead, _tables(conn))
            for dead in ("idx_pipeline_runs_feature_id",
                         "idx_pipeline_steps_run_id",
                         "idx_pipeline_events_run_id",
                         "idx_goal_proposals_feature_id",
                         "idx_goal_proposals_run_id"):
                self.assertNotIn(dead, _indexes(conn))
            # The pre-existing card is untouched.
            row = conn.execute(
                "SELECT id, title FROM cards WHERE id = 'c1'").fetchone()
            self.assertEqual(tuple(row), ("c1", "Old card"))
        finally:
            conn.close()

    def test_step_up_from_version_11(self):
        """A database at v11 (pre-event-queue) steps up and gains the
        durable event-queue tables — with existing card data untouched."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            # Simulate an older version: apply only migrations 1-11.
            partial = migrations.Schema("board", schema.migrations[:11])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn), 11)
            self.assertNotIn("events_log", _tables(conn))
            self.assertNotIn("event_cursors", _tables(conn))
            # Existing data survives the step-up untouched.
            conn.execute(
                "INSERT INTO cards (id, title, description, column, "
                "position, created, updated) "
                "VALUES ('c1', 'Old card', '', 'todo', 1.0, 1.0, 1.0)")

            # Step up with the full schema: the event-queue migration
            # (and the later event-queue additions) run.
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 29)
            self.assertIn("events_log", _tables(conn))
            self.assertIn("event_cursors", _tables(conn))
            self.assertEqual(_columns(conn, "events_log"), [
                "seq", "channel", "payload", "created", "type"])
            self.assertEqual(_columns(conn, "event_cursors"), [
                "consumer", "last_seq", "updated"])
            self.assertIn("idx_events_log_created", _indexes(conn))
            # The pre-existing card is untouched.
            row = conn.execute(
                "SELECT id, title FROM cards WHERE id = 'c1'").fetchone()
            self.assertEqual(tuple(row), ("c1", "Old card"))
            # The tables are usable: a log row with an autoincrement seq,
            # and a per-consumer cursor upsert.
            conn.execute(
                "INSERT INTO events_log (channel, payload, created) "
                "VALUES ('board', '{}', 1.0)")
            conn.execute(
                "INSERT INTO events_log (channel, payload, created) "
                "VALUES ('board', '{}', 1.0)")
            seqs = [r[0] for r in conn.execute(
                "SELECT seq FROM events_log ORDER BY seq")]
            self.assertEqual(seqs, [1, 2])
            conn.execute(
                "INSERT INTO event_cursors (consumer, last_seq, updated) "
                "VALUES ('consumer-a', 2, 1.0)")
            row = conn.execute(
                "SELECT last_seq FROM event_cursors "
                "WHERE consumer = 'consumer-a'").fetchone()
            self.assertEqual(row[0], 2)
        finally:
            conn.close()

    def test_step_up_from_version_12(self):
        """A database at v12 (pre-watch-subscriptions) steps up and gains
        the watch_subscriptions table — with existing card data
        untouched."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            # Simulate an older version: apply only migrations 1-12.
            partial = migrations.Schema("board", schema.migrations[:12])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn), 12)
            self.assertNotIn("watch_subscriptions", _tables(conn))
            # Existing data survives the step-up untouched.
            conn.execute(
                "INSERT INTO cards (id, title, description, column, "
                "position, created, updated) "
                "VALUES ('c1', 'Old card', '', 'todo', 1.0, 1.0, 1.0)")

            # Step up with the full schema: the watch migration (and
            # the later event-queue additions) run.
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 29)
            self.assertIn("watch_subscriptions", _tables(conn))
            self.assertEqual(_columns(conn, "watch_subscriptions"), [
                "id", "chat_id", "target_kind", "target_id", "condition",
                "status", "created", "fired_at", "call_id", "delivered_at"])
            self.assertIn("idx_watch_subscriptions_target", _indexes(conn))
            self.assertIn("idx_watch_subscriptions_chat_id",
                          _indexes(conn))
            # The pre-existing card is untouched.
            row = conn.execute(
                "SELECT id, title FROM cards WHERE id = 'c1'").fetchone()
            self.assertEqual(tuple(row), ("c1", "Old card"))
            # The table is usable: a pending subscription with an
            # autoincrement id, and the CHECK constraints reject
            # unknown kinds and statuses.
            conn.execute(
                "INSERT INTO watch_subscriptions "
                "(chat_id, target_kind, target_id, condition, created) "
                "VALUES ('chat-1', 'goal', 'g1', 'any', 1.0)")
            row = conn.execute(
                "SELECT id, status, fired_at FROM watch_subscriptions "
                "WHERE chat_id = 'chat-1'").fetchone()
            self.assertEqual((row[0], row[1], row[2]), (1, "pending", None))
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO watch_subscriptions "
                    "(chat_id, target_kind, target_id, condition, "
                    "created) VALUES ('chat-1', 'card', 'g1', 'any', 1.0)")
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO watch_subscriptions "
                    "(chat_id, target_kind, target_id, condition, "
                    "status, created) VALUES ('chat-1', 'goal', 'g1', "
                    "'any', 'nope', 1.0)")
        finally:
            conn.close()

    def test_step_up_from_version_14_adds_cancelled_status(self):
        """A database at v14 (pre-cancel-watch) steps up: the
        ``watch_subscriptions`` table is rebuilt with the extended
        status vocabulary — existing rows copy untouched, the
        ``cancelled`` status is accepted, and the old statuses still
        work while unknown ones are rejected."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            # Simulate an older version: apply only migrations 1-14.
            partial = migrations.Schema("board", schema.migrations[:14])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn), 14)
            # Existing subscription rows in the old vocabulary.
            conn.execute(
                "INSERT INTO watch_subscriptions "
                "(chat_id, target_kind, target_id, condition, created) "
                "VALUES ('chat-1', 'goal', 'g1', 'any', 1.0)")
            conn.execute(
                "INSERT INTO watch_subscriptions "
                "(chat_id, target_kind, target_id, condition, status, "
                "created, fired_at) VALUES ('chat-1', 'goal', 'g2', "
                "'done', 'fired', 2.0, 3.0)")

            # Step up with the full schema: the cancelled-status
            # migration runs (the table rebuild).
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 29)
            self.assertEqual(_columns(conn, "watch_subscriptions"), [
                "id", "chat_id", "target_kind", "target_id", "condition",
                "status", "created", "fired_at", "call_id", "delivered_at"])
            self.assertIn("idx_watch_subscriptions_target", _indexes(conn))
            self.assertIn("idx_watch_subscriptions_chat_id",
                          _indexes(conn))
            # The pre-existing rows copied untouched (ids preserved).
            rows = conn.execute(
                "SELECT id, chat_id, status, fired_at FROM "
                "watch_subscriptions ORDER BY id").fetchall()
            self.assertEqual([tuple(r) for r in rows], [
                (1, "chat-1", "pending", None),
                (2, "chat-1", "fired", 3.0)])
            # The new status is accepted; the old ones still work;
            # unknown statuses are still rejected.
            conn.execute(
                "INSERT INTO watch_subscriptions "
                "(chat_id, target_kind, target_id, condition, status, "
                "created) VALUES ('chat-1', 'goal', 'g3', 'any', "
                "'cancelled', 4.0)")
            conn.execute(
                "INSERT INTO watch_subscriptions "
                "(chat_id, target_kind, target_id, condition, status, "
                "created) VALUES ('chat-1', 'goal', 'g4', 'any', "
                "'expired', 5.0)")
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO watch_subscriptions "
                    "(chat_id, target_kind, target_id, condition, "
                    "status, created) VALUES ('chat-1', 'goal', 'g5', "
                    "'any', 'nope', 6.0)")
        finally:
            conn.close()

    def test_step_up_from_version_16_adds_send_to_loop(self):
        """A database at v16 (pre-send-to-loop) steps up: the
        ``card_comments`` table gains the ``send_to_loop`` flag column,
        backfilled to 1 (default on) for pre-existing rows."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            # Simulate an older version: apply only migrations 1-16.
            partial = migrations.Schema("board", schema.migrations[:16])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn), 16)
            self.assertNotIn("send_to_loop", _columns(conn, "card_comments"))
            # Existing comment rows survive the step-up.
            conn.execute(
                "INSERT INTO card_comments (card_id, author, text, "
                "created) VALUES ('c1', 'user', 'note', 1.0)")

            # Step up with the full schema: the flag migration runs.
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 29)
            self.assertEqual(_columns(conn, "card_comments"), [
                "id", "card_id", "author", "text", "created",
                "send_to_loop"])
            # The pre-existing row is backfilled with the default (on).
            row = conn.execute(
                "SELECT text, send_to_loop FROM card_comments "
                "WHERE card_id = 'c1'").fetchone()
            self.assertEqual(tuple(row), ("note", 1))
            # The flag is mutable: flipping it does not touch the text.
            conn.execute(
                "UPDATE card_comments SET send_to_loop = 0 "
                "WHERE card_id = 'c1'")
            row = conn.execute(
                "SELECT text, send_to_loop FROM card_comments "
                "WHERE card_id = 'c1'").fetchone()
            self.assertEqual(tuple(row), ("note", 0))
        finally:
            conn.close()

    def test_step_up_from_version_17_adds_parentless_insert_trigger(self):
        """A database at v17 (pre-trigger) steps up: the
        ``cards_require_feature_parent`` trigger is created, existing
        cards (including parentless ones) migrate cleanly and stay
        untouched, and a raw insert with NULL ``feature_id`` is
        rejected — while clearing ``feature_id`` via UPDATE (the
        sanctioned done-card exception in ``delete_feature``) still
        works."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            # Simulate an older version: apply only migrations 1-17.
            partial = migrations.Schema("board", schema.migrations[:17])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn), 17)
            # Pre-existing cards, including a parentless one (the
            # column was nullable before the trigger existed).
            conn.execute(
                "INSERT INTO cards (id, title, description, column, "
                "position, created, updated) "
                "VALUES ('c1', 'Old card', '', 'todo', 1.0, 1.0, 1.0)")
            conn.execute(
                "INSERT INTO cards (id, title, description, column, "
                "position, feature_id, created, updated) "
                "VALUES ('c2', 'Scoped card', '', 'todo', 2.0, 'f1', "
                "1.0, 1.0)")

            # Step up with the full schema: the trigger migration runs.
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 29)
            triggers = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger'")]
            self.assertIn("cards_require_feature_parent", triggers)
            # The trigger does not touch existing rows. The scoped card
            # keeps its parent; the parentless non-done card is
            # re-parented by the backfill migration into the
            # "Unfiled goals" feature.
            rows = conn.execute(
                "SELECT id, title, feature_id FROM cards ORDER BY id"
            ).fetchall()
            self.assertEqual(rows[1], ("c2", "Scoped card", "f1"))
            self.assertEqual(rows[0][0], "c1")
            self.assertEqual(rows[0][1], "Old card")
            self.assertIsNotNone(rows[0][2])
            title = conn.execute(
                "SELECT title FROM features WHERE id = ?", (rows[0][2],)
            ).fetchone()[0]
            self.assertEqual(title, UNFILED_FEATURE_TITLE)
            # A raw insert with NULL feature_id is rejected.
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO cards (id, title, description, column, "
                    "position, created, updated) "
                    "VALUES ('c3', 'Parentless', '', 'todo', 3.0, "
                    "1.0, 1.0)")
            # An insert WITH a feature parent still works.
            conn.execute(
                "INSERT INTO cards (id, title, description, column, "
                "position, feature_id, created, updated) "
                "VALUES ('c4', 'Scoped', '', 'todo', 4.0, 'f1', "
                "1.0, 1.0)")
            # The sanctioned done-card exception is an UPDATE: clearing
            # feature_id (delete_feature's NULL-clearing) is not
            # covered by the trigger and still works.
            conn.execute(
                "UPDATE cards SET feature_id = NULL WHERE id = 'c4'")
            row = conn.execute(
                "SELECT feature_id FROM cards WHERE id = 'c4'").fetchone()
            self.assertIsNone(row[0])
        finally:
            conn.close()

    def test_fresh_database_has_parentless_insert_trigger(self):
        """A fresh database runs the trigger migration: the trigger
        exists and rejects a parentless raw insert from the start."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 29)
            triggers = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger'")]
            self.assertIn("cards_require_feature_parent", triggers)
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO cards (id, title, description, column, "
                    "position, created, updated) "
                    "VALUES ('c1', 'Parentless', '', 'todo', 1.0, "
                    "1.0, 1.0)")
        finally:
            conn.close()

    def test_migrate_twice_is_a_noop(self):
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            schema.migrate(conn)
            before = conn.execute(
                "SELECT type, name, sql FROM sqlite_master "
                "ORDER BY type, name").fetchall()
            schema.migrate(conn)
            after = conn.execute(
                "SELECT type, name, sql FROM sqlite_master "
                "ORDER BY type, name").fetchall()
            self.assertEqual(before, after)
        finally:
            conn.close()

    def test_fresh_build_equals_step_up(self):
        schema = board_migrations.BOARD_SCHEMA
        fresh = self._connect()
        try:
            schema.migrate(fresh)
            stepped_path = os.path.join(self.tmpdir, "stepped.db")
            # Migration-style connection (autocommit); the journal-mode
            # seam keeps the throwaway database off WAL.
            stepped = migrations.connect(stepped_path, journal_mode="OFF")
            try:
                for m in schema.migrations:
                    partial = migrations.Schema("board", [m])
                    partial.migrate(stepped)
                fresh_master = fresh.execute(
                    "SELECT type, name, sql FROM sqlite_master "
                    "ORDER BY type, name").fetchall()
                stepped_master = stepped.execute(
                    "SELECT type, name, sql FROM sqlite_master "
                    "ORDER BY type, name").fetchall()
                self.assertEqual(fresh_master, stepped_master)
                self.assertEqual(_user_version(fresh), _user_version(stepped))
            finally:
                stepped.close()
        finally:
            fresh.close()


if __name__ == "__main__":
    unittest.main()

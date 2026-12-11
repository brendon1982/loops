#!/usr/bin/env python3
"""Step-up tests for the board schemas (ralphman/board_migrations.py).

Follows the pattern in test_migrations.py: fresh databases run all
migrations from 0; older versions are simulated and stepped up.

Run with:  python -m unittest ralphman.tests.test_board_migrations -v
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile
import unittest

# Import both modules through the ralphman package. Importing them bare
# (via a sys.path entry pointing at ralphman/) would load a *second copy*
# of each module under a different name; the copy would re-register its
# Schema objects in the shared registry, breaking identity comparisons
# depending on which test module ran first in the process.
# Make the workspace root importable so ``from ralphman import ...``
# works no matter where the test runner is started from.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from ralphman import migrations  # noqa: E402,F401
from ralphman.migrations import board_migrations  # noqa: E402,F401

get_schema = migrations.get_schema


def _user_version(conn):
    return conn.execute("PRAGMA user_version").fetchone()[0]


def _tables(conn):
    return sorted(r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%'"))


def _columns(conn, table):
    return [r[1] for r in conn.execute("PRAGMA table_info(%s)" % table)]


def _indexes(conn):
    return sorted(r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='index' "
        "AND name NOT LIKE 'sqlite_%'"))


class BoardSchemaRegistrationTests(unittest.TestCase):
    def test_schemas_are_registered(self):
        # Compare by name and version, not object identity: when
        # test_board.py runs first in the same process, its bare
        # ``import board_migrations`` loads a second copy of the module
        # under a different name, which re-registers its Schema objects
        # in the shared registry. The registered copy may therefore be
        # either module object; what matters is that the registry holds
        # a schema with the right name and latest version.
        board = migrations.get_schema("board")
        self.assertEqual(board.name, "board")
        self.assertEqual(board.latest_version, 13)
        goal = migrations.get_schema("goal")
        self.assertEqual(goal.name, "goal")
        self.assertEqual(goal.latest_version, 5)

    def test_board_schema_versions(self):
        self.assertEqual(board_migrations.BOARD_SCHEMA.latest_version, 13)

    def test_goal_schema_versions(self):
        self.assertEqual(board_migrations.GOAL_SCHEMA.latest_version, 5)


class BoardSchemaTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-board-mig-test-")
        self.db_path = os.path.join(self.tmpdir, "board.db")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _connect(self):
        return migrations.connect(self.db_path)

    def test_fresh_database_runs_all_migrations(self):
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            self.assertEqual(schema.current_version(conn), 0)
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 13)
            # FTS5 creates shadow tables (card_search_data, _idx, ...);
            # filter them out so the assertion covers user tables only.
            self.assertEqual(
                [t for t in _tables(conn) if not t.startswith("card_search_")],
                ["card_comments", "card_history", "card_links",
                 "card_search", "card_tags", "cards", "event_cursors",
                 "events_log", "features", "goal_proposals", "loop_config",
                 "pipeline_events", "pipeline_runs", "pipeline_steps",
                 "tags", "watch_subscriptions"])
            self.assertEqual(_columns(conn, "loop_config"),
                             ["id", "prompt", "updated"])
            self.assertEqual(_columns(conn, "features"), [
                "id", "title", "description", "status", "position",
                "needs_attention", "worktree_path", "created", "updated",
            ])
            self.assertEqual(_columns(conn, "card_comments"), [
                "id", "card_id", "author", "text", "created"])
            self.assertEqual(_columns(conn, "card_links"), [
                "id", "from_id", "to_id", "kind", "created"])
            self.assertEqual(_columns(conn, "tags"), ["id", "name"])
            self.assertEqual(_columns(conn, "card_tags"),
                             ["card_id", "tag_id", "created"])
            self.assertEqual(_columns(conn, "cards"), [
                "id", "title", "description", "column", "position",
                "workspace", "instance", "goal_db",
                "created", "updated", "started_at", "finished_at",
                "exit_status", "error", "feature_id",
            ])
            self.assertEqual(_columns(conn, "card_history"), [
                "id", "card_id", "from_column", "to_column",
                "reason", "exit_status", "error", "created",
            ])
            self.assertIn("idx_card_history_card_id", _indexes(conn))
            self.assertIn("idx_cards_feature_id", _indexes(conn))
            self.assertEqual(_columns(conn, "pipeline_runs"), [
                "id", "feature_id", "round", "status", "started",
                "finished", "outcome"])
            self.assertEqual(_columns(conn, "pipeline_steps"), [
                "id", "run_id", "name", "system_prompt", "status",
                "started", "finished", "tokens", "steps", "error"])
            self.assertEqual(_columns(conn, "pipeline_events"), [
                "seq", "run_id", "step_id", "iteration", "kind", "step",
                "payload", "created"])
            self.assertEqual(_columns(conn, "goal_proposals"), [
                "id", "feature_id", "run_id", "title", "body",
                "rationale", "status", "created", "materialized_card_id"])
            self.assertEqual(_columns(conn, "events_log"), [
                "seq", "channel", "payload", "created"])
            self.assertEqual(_columns(conn, "event_cursors"), [
                "consumer", "last_seq", "updated"])
            self.assertEqual(_columns(conn, "watch_subscriptions"), [
                "id", "chat_id", "target_kind", "target_id", "condition",
                "status", "created", "fired_at"])
            for index in ("idx_pipeline_runs_feature_id",
                          "idx_pipeline_steps_run_id",
                          "idx_pipeline_events_run_id",
                          "idx_goal_proposals_feature_id",
                          "idx_goal_proposals_run_id",
                          "idx_events_log_created",
                          "idx_watch_subscriptions_target",
                          "idx_watch_subscriptions_chat_id"):
                self.assertIn(index, _indexes(conn))
        finally:
            conn.close()

    def test_step_up_from_version_2(self):
        """A database at v2 (cards + history tables, no index) steps up."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            # Simulate an older version: apply only migration 1.
            partial = migrations.Schema("board", schema.migrations[:2])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn), 2)
            self.assertNotIn("idx_card_history_card_id", _indexes(conn))

            # Step up with the full schema: the remaining migrations run.
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 13)
            self.assertIn("idx_card_history_card_id", _indexes(conn))
        finally:
            conn.close()

    def test_step_up_from_version_3(self):
        """A database at v3 (pre-FTS5) steps up and gains card_search."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            # Simulate an older version: apply only migrations 1-3.
            partial = migrations.Schema("board", schema.migrations[:3])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn), 3)
            self.assertNotIn("card_search", _tables(conn))

            # Step up with the full schema: the FTS5 migration runs.
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 13)
            self.assertIn("card_search", _tables(conn))
            # The FTS table is usable: insert and match a row.
            conn.execute(
                "INSERT INTO card_search (card_id, source, text) "
                "VALUES ('c1', 'card', 'hello world')")
            hits = conn.execute(
                "SELECT card_id FROM card_search "
                "WHERE card_search MATCH 'hello'").fetchall()
            self.assertEqual([r[0] for r in hits], ["c1"])
        finally:
            conn.close()

    def test_step_up_from_version_4(self):
        """A database at v4 (pre-tags) steps up and gains the tag tables."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            # Simulate an older version: apply only migrations 1-4.
            partial = migrations.Schema("board", schema.migrations[:4])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn), 4)
            self.assertNotIn("tags", _tables(conn))
            self.assertNotIn("card_tags", _tables(conn))

            # Step up with the full schema: the tag migration runs.
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 13)
            self.assertIn("tags", _tables(conn))
            self.assertIn("card_tags", _tables(conn))
            # card_tags.card_id is deliberately NOT a foreign key.
            fks = conn.execute("PRAGMA foreign_key_list(card_tags)").fetchall()
            self.assertEqual([fk[2] for fk in fks], ["tags"])
            # The tag tables are usable: a tag links to a card id that
            # is not (and need not be) present in the cards table.
            conn.execute("INSERT INTO tags (name) VALUES ('urgent')")
            tag_id = conn.execute(
                "SELECT id FROM tags WHERE name = 'urgent'").fetchone()[0]
            conn.execute(
                "INSERT INTO card_tags (card_id, tag_id, created) "
                "VALUES ('ghost-card', ?, 1.0)", (tag_id,))
        finally:
            conn.close()

    def test_step_up_from_version_5(self):
        """A database at v5 (pre-links) steps up and gains card_links."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            # Simulate an older version: apply only migrations 1-5.
            partial = migrations.Schema("board", schema.migrations[:5])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn), 5)
            self.assertNotIn("card_links", _tables(conn))

            # Step up with the full schema: the link migration runs.
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 13)
            self.assertIn("card_links", _tables(conn))
            self.assertEqual(_columns(conn, "card_links"), [
                "id", "from_id", "to_id", "kind", "created"])
            # from_id/to_id are deliberately NOT foreign keys.
            fks = conn.execute(
                "PRAGMA foreign_key_list(card_links)").fetchall()
            self.assertEqual(fks, [])
            # The table is usable: a link between card ids that are not
            # (and need not be) present in the cards table.
            conn.execute(
                "INSERT INTO card_links (from_id, to_id, kind, created) "
                "VALUES ('ghost-a', 'ghost-b', 'depends_on', 1.0)")
            # The kind CHECK constraint rejects unknown kinds.
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO card_links (from_id, to_id, kind, "
                    "created) VALUES ('a', 'b', 'nope', 1.0)")
            # The UNIQUE constraint rejects duplicate triples.
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO card_links (from_id, to_id, kind, "
                    "created) VALUES ('ghost-a', 'ghost-b', 'depends_on', "
                    "2.0)")
        finally:
            conn.close()

    def test_step_up_from_version_6(self):
        """A database at v6 (pre-comments) steps up and gains card_comments."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            # Simulate an older version: apply only migrations 1-6.
            partial = migrations.Schema("board", schema.migrations[:6])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn), 6)
            self.assertNotIn("card_comments", _tables(conn))

            # Step up with the full schema: the comment migration runs.
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 13)
            self.assertIn("card_comments", _tables(conn))
            self.assertEqual(_columns(conn, "card_comments"), [
                "id", "card_id", "author", "text", "created"])
            # card_id is deliberately NOT a foreign key.
            fks = conn.execute(
                "PRAGMA foreign_key_list(card_comments)").fetchall()
            self.assertEqual(fks, [])
            self.assertIn("idx_card_comments_card_id", _indexes(conn))
            # The table is usable: a comment on a card id that is not
            # (and need not be) present in the cards table.
            conn.execute(
                "INSERT INTO card_comments (card_id, author, text, "
                "created) VALUES ('ghost-card', 'user', 'note', 1.0)")
        finally:
            conn.close()

    def test_step_up_from_version_7(self):
        """A database at v7 (pre-loop_config) steps up and gains the table."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            # Simulate an older version: apply only migrations 1-7.
            partial = migrations.Schema("board", schema.migrations[:7])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn), 7)
            self.assertNotIn("loop_config", _tables(conn))

            # Step up with the full schema: the loop_config migration runs.
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 13)
            self.assertIn("loop_config", _tables(conn))
            self.assertEqual(_columns(conn, "loop_config"),
                             ["id", "prompt", "updated"])
            # The table is usable: the single-row prompt config.
            conn.execute(
                "INSERT INTO loop_config (id, prompt, updated) "
                "VALUES (1, 'do the thing', 1.0)")
            row = conn.execute(
                "SELECT prompt FROM loop_config WHERE id = 1").fetchone()
            self.assertEqual(row[0], "do the thing")
        finally:
            conn.close()

    def test_step_up_from_version_8(self):
        """A database at v8 (pre-features) steps up and gains the feature
        schema: the ``features`` table, ``cards.feature_id``, and its
        index — with existing card data untouched."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            # Simulate an older version: apply only migrations 1-8.
            partial = migrations.Schema("board", schema.migrations[:8])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn), 8)
            self.assertNotIn("features", _tables(conn))
            self.assertNotIn("feature_id", _columns(conn, "cards"))
            # Existing data survives the step-up untouched.
            conn.execute(
                "INSERT INTO cards (id, title, description, column, "
                "position, created, updated) "
                "VALUES ('c1', 'Old card', '', 'todo', 1.0, 1.0, 1.0)")

            # Step up with the full schema: the feature migrations run.
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 13)
            self.assertIn("features", _tables(conn))
            self.assertEqual(_columns(conn, "features"), [
                "id", "title", "description", "status", "position",
                "needs_attention", "worktree_path", "created", "updated",
            ])
            self.assertIn("feature_id", _columns(conn, "cards"))
            self.assertIn("idx_cards_feature_id", _indexes(conn))
            # The pre-existing card is untouched, with feature_id NULL.
            row = conn.execute(
                "SELECT id, title, feature_id FROM cards WHERE id = 'c1'").\
                fetchone()
            self.assertEqual(tuple(row), ("c1", "Old card", None))
            # The features table is usable: the status CHECK constraint
            # rejects unknown statuses.
            conn.execute(
                "INSERT INTO features (id, title, description, status, "
                "position, needs_attention, created, updated) "
                "VALUES ('f1', 'Feature', '', 'draft', 1.0, 0, 1.0, 1.0)")
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO features (id, title, description, status, "
                    "position, needs_attention, created, updated) "
                    "VALUES ('f2', 'Bad', '', 'nope', 1.0, 0, 1.0, 1.0)")
        finally:
            conn.close()

    def test_step_up_from_version_10(self):
        """A database at v10 (pre-pipeline) steps up and gains the
        pipeline tables — with existing card data untouched."""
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

            # Step up with the full schema: the pipeline migration runs.
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 13)
            self.assertIn("pipeline_runs", _tables(conn))
            self.assertIn("pipeline_steps", _tables(conn))
            self.assertIn("pipeline_events", _tables(conn))
            self.assertIn("goal_proposals", _tables(conn))
            self.assertEqual(_columns(conn, "pipeline_runs"), [
                "id", "feature_id", "round", "status", "started",
                "finished", "outcome"])
            self.assertEqual(_columns(conn, "pipeline_steps"), [
                "id", "run_id", "name", "system_prompt", "status",
                "started", "finished", "tokens", "steps", "error"])
            self.assertEqual(_columns(conn, "pipeline_events"), [
                "seq", "run_id", "step_id", "iteration", "kind", "step",
                "payload", "created"])
            self.assertEqual(_columns(conn, "goal_proposals"), [
                "id", "feature_id", "run_id", "title", "body",
                "rationale", "status", "created", "materialized_card_id"])
            for index in ("idx_pipeline_runs_feature_id",
                          "idx_pipeline_steps_run_id",
                          "idx_pipeline_events_run_id",
                          "idx_goal_proposals_feature_id",
                          "idx_goal_proposals_run_id"):
                self.assertIn(index, _indexes(conn))
            # The pre-existing card is untouched.
            row = conn.execute(
                "SELECT id, title FROM cards WHERE id = 'c1'").fetchone()
            self.assertEqual(tuple(row), ("c1", "Old card"))
            # The tables are usable: a run, a step, an event, and a
            # proposal round-trip; the proposal status CHECK rejects
            # unknown statuses.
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

            # Step up with the full schema: the event-queue migration runs.
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 13)
            self.assertIn("events_log", _tables(conn))
            self.assertIn("event_cursors", _tables(conn))
            self.assertEqual(_columns(conn, "events_log"), [
                "seq", "channel", "payload", "created"])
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

            # Step up with the full schema: the watch migration runs.
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 13)
            self.assertIn("watch_subscriptions", _tables(conn))
            self.assertEqual(_columns(conn, "watch_subscriptions"), [
                "id", "chat_id", "target_kind", "target_id", "condition",
                "status", "created", "fired_at"])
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


class GoalSchemaTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-goal-mig-test-")
        self.db_path = os.path.join(self.tmpdir, "goal-x.db")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _connect(self):
        return migrations.connect(self.db_path)

    def test_fresh_database_runs_all_migrations(self):
        schema = board_migrations.GOAL_SCHEMA
        conn = self._connect()
        try:
            self.assertEqual(schema.current_version(conn), 0)
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 5)
            self.assertEqual(_tables(conn),
                             ["events", "exported", "goal", "iterations",
                              "progress"])
            self.assertEqual(_columns(conn, "goal"),
                             ["id", "title", "body", "prompt"])
            self.assertEqual(_columns(conn, "iterations"), [
                "number", "status", "started", "finished", "steps", "tokens"])
            self.assertEqual(_columns(conn, "events"), [
                "seq", "iteration", "kind", "step", "payload", "created"])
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

            # Step up with the full schema: the progress migration runs.
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 5)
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

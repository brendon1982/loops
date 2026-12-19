#!/usr/bin/env python3
"""Step-up tests for the board schema (ralphman/board_migrations.py).

Split out of the former ``test_board_migrations.py`` (goal: split by
area). Follows the pattern in test_migrations.py: fresh databases run
all migrations from 0; older versions are simulated and stepped up.
The shared harness lives in ``board_migrations_helpers.py``.

Run with:  python -m unittest ralphman.tests.test_board_migrations_upgrade -v
"""

import os
import sqlite3
import unittest

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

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


class BoardSchemaTests(BoardMigrationsTestCase):
    def test_fresh_database_runs_all_migrations(self):
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            self.assertEqual(schema.current_version(conn), 0)
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 22)
            # FTS5 creates shadow tables (card_search_data, _idx, ...);
            # filter them out so the assertion covers user tables only.
            self.assertEqual(
                [t for t in _tables(conn) if not t.startswith("card_search_")],
                ["card_comments", "card_history", "card_links",
                 "card_search", "card_tags", "cards", "dead_letter",
                 "event_cursors", "events_log", "features",
                 "goal_proposals", "pipeline_events",
                 "pipeline_runs", "pipeline_steps", "tags",
                 "watch_subscriptions"])
            # loop_config was created by migration 8 and dropped by
            # migration 22; a fresh database never carries it.
            self.assertNotIn("loop_config", _tables(conn))
            self.assertEqual(_columns(conn, "features"), [
                "id", "title", "description", "status", "position",
                "needs_attention", "worktree_path",
                "created", "updated", "branch", "base_sha",
            ])
            self.assertEqual(_columns(conn, "card_comments"), [
                "id", "card_id", "author", "text", "created",
                "send_to_loop"])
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
            # The durable event row carries the event type in
            # its own column, and the dead-letter table exists.
            self.assertEqual(_columns(conn, "events_log"), [
                "seq", "channel", "payload", "created", "type"])
            self.assertEqual(_columns(conn, "event_cursors"), [
                "consumer", "last_seq", "updated"])
            self.assertEqual(_columns(conn, "dead_letter"), [
                "id", "consumer", "seq", "channel", "type", "payload",
                "attempts", "error", "created"])
            self.assertEqual(_columns(conn, "watch_subscriptions"), [
                "id", "chat_id", "target_kind", "target_id", "condition",
                "status", "created", "fired_at", "call_id", "delivered_at"])
            for index in ("idx_pipeline_runs_feature_id",
                          "idx_pipeline_steps_run_id",
                          "idx_pipeline_events_run_id",
                          "idx_goal_proposals_feature_id",
                          "idx_goal_proposals_run_id",
                          "idx_events_log_created",
                          "idx_dead_letter_consumer",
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
            self.assertEqual(schema.current_version(conn), 22)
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
            self.assertEqual(schema.current_version(conn), 22)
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
            self.assertEqual(schema.current_version(conn), 22)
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
            self.assertEqual(schema.current_version(conn), 22)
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
            self.assertEqual(schema.current_version(conn), 22)
            self.assertIn("card_comments", _tables(conn))
            self.assertEqual(_columns(conn, "card_comments"), [
                "id", "card_id", "author", "text", "created",
                "send_to_loop"])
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
        """A database at v7 (pre-loop_config) steps up: the table is
        created by migration 8 and dropped again by migration 22, so
        the fully migrated database never carries it."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            # Simulate an older version: apply only migrations 1-7.
            partial = migrations.Schema("board", schema.migrations[:7])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn), 7)
            self.assertNotIn("loop_config", _tables(conn))

            # Step up partway (through migration 8): the loop_config
            # table exists and is usable.
            through_eight = migrations.Schema(
                "board", schema.migrations[:8])
            through_eight.migrate(conn)
            self.assertEqual(schema.current_version(conn), 8)
            self.assertIn("loop_config", _tables(conn))
            conn.execute(
                "INSERT INTO loop_config (id, prompt, updated) "
                "VALUES (1, 'do the thing', 1.0)")
            row = conn.execute(
                "SELECT prompt FROM loop_config WHERE id = 1").fetchone()
            self.assertEqual(row[0], "do the thing")

            # Step up the rest: the drop migration (22) removes the
            # table, seeded row included.
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 22)
            self.assertNotIn("loop_config", _tables(conn))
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
            self.assertEqual(schema.current_version(conn), 22)
            self.assertIn("features", _tables(conn))
            self.assertEqual(_columns(conn, "features"), [
                "id", "title", "description", "status", "position",
                "needs_attention", "worktree_path",
                "created", "updated", "branch", "base_sha",
            ])
            self.assertIn("feature_id", _columns(conn, "cards"))
            self.assertIn("idx_cards_feature_id", _indexes(conn))
            # The pre-existing card is re-parented by the backfill
            # migration into the "Unfiled goals" feature (it is a
            # non-done parentless card violating the invariant).
            row = conn.execute(
                "SELECT id, title, feature_id FROM cards WHERE id = 'c1'").\
                fetchone()
            self.assertEqual(row[0], "c1")
            self.assertEqual(row[1], "Old card")
            self.assertIsNotNone(row[2])
            title = conn.execute(
                "SELECT title FROM features WHERE id = ?", (row[2],)
            ).fetchone()[0]
            self.assertEqual(title, UNFILED_FEATURE_TITLE)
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

    def test_step_up_from_version_20(self):
        """A database at v20 (pre-worktree-columns) steps up: the
        ``features`` table gains ``branch`` and ``base_sha`` and the
        existing feature rows keep ``NULL`` in both."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            # Simulate an older version: apply only migrations 1-20.
            partial = migrations.Schema(
                "board", [m for m in schema.migrations if m.version <= 20])
            partial.migrate(conn)
            self.assertEqual(schema.current_version(conn), 20)
            self.assertNotIn("branch", _columns(conn, "features"))
            self.assertNotIn("base_sha", _columns(conn, "features"))
            # A pre-existing feature row survives the step-up.
            conn.execute(
                "INSERT INTO features (id, title, description, status, "
                "position, needs_attention, created, updated) "
                "VALUES ('f1', 'Feature', '', 'draft', 1.0, 0, 1.0, 1.0)")

            # Step up with the full schema: the worktree-columns
            # migration runs.
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 22)
            self.assertEqual(_columns(conn, "features"), [
                "id", "title", "description", "status", "position",
                "needs_attention", "worktree_path",
                "created", "updated", "branch", "base_sha",
            ])
            row = conn.execute(
                "SELECT worktree_path, branch, base_sha FROM features "
                "WHERE id = 'f1'").fetchone()
            self.assertEqual(row, (None, None, None))
            # The new columns are writable.
            conn.execute(
                "UPDATE features SET worktree_path = '/wt/f1', "
                "branch = 'feature/f1', base_sha = 'abc1234' WHERE id = "
                "'f1'")
            row = conn.execute(
                "SELECT worktree_path, branch, base_sha FROM features "
                "WHERE id = 'f1'").fetchone()
            self.assertEqual(row, ('/wt/f1', 'feature/f1', 'abc1234'))
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Backfill tests for the parentless-card repair migration.

Covers the migration that re-parents non-done cards with NULL
``feature_id`` into a single "Unfiled goals" feature, leaves done
parentless cards NULL (the sanctioned ``delete_feature`` exception),
and keeps the insert-time trigger enforcing the invariant afterwards.

Seeding trick: the legacy database is stepped to v18 (the trigger
migration), then the trigger is dropped so parentless rows can be
seeded with raw SQL — the v18 trigger would otherwise reject them.
In a real database the trigger has existed since v18, so this drop is
only an artifact of the seeding, not a production path.

The shared harness lives in ``board_migrations_helpers.py``.

Run with:  python -m unittest ralphman.tests.board.test_board_migrations_backfill -v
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
    _user_version,
)

from ralphman.migrations.board_schema_migrations import (  # noqa: E402
    UNFILED_FEATURE_TITLE,
)


def _seed_legacy_db(test, conn):
    """Step a fresh database to v18 and seed parentless cards.

    Applies migrations 1-18, drops the ``cards_require_feature_parent``
    trigger (so raw NULL-feature_id inserts are accepted for seeding),
    and inserts three cards:

    - ``legacy-backlog``: parentless, non-done — violates the invariant.
    - ``legacy-done``: parentless, done — sanctioned exception, stays NULL.
    - ``scoped``: already has a feature parent — must stay untouched.

    Returns the id of the pre-existing feature the scoped card points at.
    """
    schema = board_migrations.BOARD_SCHEMA
    partial = migrations.Schema("board", schema.migrations[:18])
    partial.migrate(conn)
    assert schema.current_version(conn) == 18
    conn.execute("DROP TRIGGER cards_require_feature_parent")
    conn.execute(
        "INSERT INTO features (id, title, description, status, position, "
        "needs_attention, created, updated) "
        "VALUES ('f-existing', 'Existing feature', '', 'draft', 1.0, 0, "
        "1.0, 1.0)")
    conn.execute(
        "INSERT INTO cards (id, title, description, column, position, "
        "created, updated) "
        "VALUES ('legacy-backlog', 'Legacy backlog card', '', 'backlog', "
        "1.0, 1.0, 1.0)")
    conn.execute(
        "INSERT INTO cards (id, title, description, column, position, "
        "created, updated) "
        "VALUES ('legacy-done', 'Legacy done card', '', 'done', 2.0, "
        "1.0, 1.0)")
    conn.execute(
        "INSERT INTO cards (id, title, description, column, position, "
        "feature_id, created, updated) "
        "VALUES ('scoped', 'Scoped card', '', 'todo', 3.0, 'f-existing', "
        "1.0, 1.0)")
    conn.commit()
    return "f-existing"


def _triggers(conn):
    return [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger'")]


def _feature_rows(conn):
    return conn.execute(
        "SELECT id, title, status FROM features ORDER BY position"
    ).fetchall()


class BackfillMigrationTests(BoardMigrationsTestCase):
    def test_backfill_reparents_non_done_parentless_cards(self):
        """A legacy database with parentless cards steps up: the
        non-done parentless card is re-parented into a single
        "Unfiled goals" feature (with the store's feature-create
        bookkeeping), the done parentless card stays NULL, and the
        scoped card is untouched."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            _seed_legacy_db(self, conn)

            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 29)

            # Exactly one feature was created: the backfill feature.
            features = _feature_rows(conn)
            self.assertEqual(len(features), 2)
            unfiled = [f for f in features if f[1] == UNFILED_FEATURE_TITLE]
            self.assertEqual(len(unfiled), 1)
            unfiled_id = unfiled[0][0]
            self.assertEqual(unfiled[0][2], "draft")

            # The non-done parentless card was re-parented; the done
            # parentless card stays NULL; the scoped card is untouched.
            rows = dict(conn.execute(
                "SELECT id, feature_id FROM cards").fetchall())
            self.assertEqual(rows["legacy-backlog"], unfiled_id)
            self.assertIsNone(rows["legacy-done"])
            self.assertEqual(rows["scoped"], "f-existing")

            # The store's feature-create bookkeeping was mirrored: one
            # history row (reason ``create``) and one search-index row.
            history = conn.execute(
                "SELECT from_column, to_column, reason FROM card_history "
                "WHERE card_id = ?", (unfiled_id,)).fetchall()
            self.assertEqual([tuple(r) for r in history],
                             [(None, "draft", "create")])
            search = conn.execute(
                "SELECT source, text FROM card_search "
                "WHERE card_id = ?", (unfiled_id,)).fetchall()
            self.assertEqual([tuple(r) for r in search],
                             [("feature", UNFILED_FEATURE_TITLE)])
        finally:
            conn.close()

    def test_backfill_leaves_trigger_enforcing_the_invariant(self):
        """After the backfill migration the insert-time trigger still
        exists and rejects new parentless raw inserts.

        The trigger is not recreated by the backfill migration (it is
        created once, at v18), so this test seeds the legacy database
        *without* dropping the trigger: the parentless rows are inserted
        first, then the trigger is created by stepping up from v17."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            # Step to v17 (pre-trigger), seed parentless rows, then step
            # up with the full schema: the trigger migration (v18) runs
            # and the backfill migration (v19) repairs the rows.
            partial = migrations.Schema("board", schema.migrations[:17])
            partial.migrate(conn)
            conn.execute(
                "INSERT INTO cards (id, title, description, column, "
                "position, created, updated) "
                "VALUES ('legacy-backlog', 'Legacy backlog card', '', "
                "'backlog', 1.0, 1.0, 1.0)")
            conn.commit()

            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 29)
            self.assertIn("cards_require_feature_parent", _triggers(conn))
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO cards (id, title, description, column, "
                    "position, created, updated) "
                    "VALUES ('c-new', 'Parentless', '', 'todo', 9.0, "
                    "1.0, 1.0)")
            # An insert WITH a feature parent still works.
            conn.execute(
                "INSERT INTO features (id, title, description, status, "
                "position, needs_attention, created, updated) "
                "VALUES ('f-existing', 'Existing feature', '', 'draft', "
                "1.0, 0, 1.0, 1.0)")
            conn.execute(
                "INSERT INTO cards (id, title, description, column, "
                "position, feature_id, created, updated) "
                "VALUES ('c-scoped', 'Scoped', '', 'todo', 10.0, "
                "'f-existing', 1.0, 1.0)")
        finally:
            conn.close()

    def test_backfill_is_idempotent(self):
        """Re-running the migration is a no-op: no second feature is
        created and no card moves."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            _seed_legacy_db(self, conn)
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 29)
            before_features = _feature_rows(conn)
            before_cards = conn.execute(
                "SELECT id, feature_id FROM cards ORDER BY id").fetchall()

            # Re-migrate: nothing is pending, so nothing runs.
            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 29)
            self.assertEqual(_feature_rows(conn), before_features)
            self.assertEqual(
                conn.execute(
                    "SELECT id, feature_id FROM cards ORDER BY id"
                ).fetchall(), before_cards)
        finally:
            conn.close()

    def test_backfill_skips_when_no_parentless_cards_exist(self):
        """A legacy database with no parentless non-done cards steps up
        without creating the backfill feature."""
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            partial = migrations.Schema("board", schema.migrations[:18])
            partial.migrate(conn)
            conn.execute("DROP TRIGGER cards_require_feature_parent")
            conn.execute(
                "INSERT INTO cards (id, title, description, column, "
                "position, created, updated) "
                "VALUES ('only-done', 'Done card', '', 'done', 1.0, "
                "1.0, 1.0)")
            conn.commit()

            schema.migrate(conn)
            self.assertEqual(schema.current_version(conn), 29)
            # No feature was created; the done card stays NULL.
            self.assertEqual(_feature_rows(conn), [])
            row = conn.execute(
                "SELECT feature_id FROM cards WHERE id = 'only-done'"
            ).fetchone()
            self.assertIsNone(row[0])
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()

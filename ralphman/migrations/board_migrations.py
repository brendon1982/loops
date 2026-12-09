#!/usr/bin/env python3
"""Versioned schema migrations for the Kanban board storage databases.

All DDL for the board databases lives here, as migrations registered in
the :mod:`migrations` registry:

* ``"board"`` — the board catalogue database (``data/board.db``): the
  ``cards`` table (the Kanban catalogue), the append-only
  ``card_history`` movement log, the ``card_search`` FTS5 index
  over card text and goal text, the ``tags`` / ``card_tags``
  card-tagging tables, the ``card_links`` relations table, the
  ``card_comments`` annotation table, and the single-row
  ``loop_config`` table (the loop's instruction text, seeded from the
  global ``loopPrompt`` setting);
* ``"goal"`` — the per-card goal database (``data/goals/goal-<id>.db``):
  the goal text, loop iterations, the event stream, and the exporter
  high-water mark.

Conventions
-----------

* Never edit a shipped migration: a schema change is a new migration
  appended below (bump the version, add the function, add it to the
  schema's list).
* Migration bodies use ``CREATE TABLE IF NOT EXISTS`` so that databases
  created by older bootstrap code (which left ``user_version`` at 0) are
  stamped by migration 0001 with no schema change — for databases whose
  schema already matches, the migration is a no-op schema-wise.
* Fresh databases run all migrations from 0; there is no separate schema
  snapshot.

Design notes
------------

* ``card_history.card_id`` is deliberately NOT a foreign key: cards can
  be deleted, and the history rows must survive deletion (the log is
  append-only and outlives the cards it describes).
* ``cards.position`` is REAL so reordering within a column is a cheap
  midpoint insert without renumbering the whole column.
* The ``goal`` table is a single-row table (``id = 1``) holding the goal
  text in three columns (``title``, ``body``, ``prompt``). A single-row
  design keeps reads/writes trivial and leaves room for a distinct
  prompt override without a key/value indirection.
* ``exported`` is a single-row table (``id = 1``) with a ``last_seq``
  high-water mark, making the log exporter idempotent and restart-safe.
* ``card_tags.card_id`` is deliberately NOT a foreign key: when a
  card is deleted its ``card_tags`` rows are removed explicitly by
  :class:`ralphman.board.BoardStore` (``delete_card``), and orphan tag
  names may remain in ``tags`` (a tag name is cheap to recreate on
  demand, so no cascade cleanup is attempted).
* ``card_links.from_id`` / ``card_links.to_id`` are deliberately NOT
  foreign keys either (the log-style tables in this schema outlive
  cards): when a card is deleted its link rows are removed explicitly
  by :class:`ralphman.board.BoardStore` (``delete_card``), and a link
  whose target card no longer exists simply resolves to ``(deleted)``.
* ``card_comments.card_id`` is deliberately NOT a foreign key: when a
  card is deleted its comment rows are removed explicitly by
  :class:`ralphman.board.BoardStore` (``delete_card``) — comments
  travel with the card and do not outlive it.
* ``card_search`` is an FTS5 virtual table indexing card ``title`` /
  ``description`` and the goal ``title`` / ``body`` of each card's goal
  database. FTS5 lives in one database while goal text lives in
  per-card databases, so the index is a single FTS table in the board
  database with columns ``(card_id, source, text)`` where ``source`` is
  ``card`` or ``goal``. Triggers cannot reach across databases, so the
  table is kept in sync by explicit rebuild/refresh calls from
  :class:`ralphman.board.BoardStore` (``rebuild_search_index`` and the
  per-card index hooks), not by DDL here.
"""

from __future__ import annotations

try:
    from . import registry as migrations
except ImportError:  # loaded as a bare top-level module (ralphman/ on sys.path)
    import registry as migrations


@migrations.migration(1, "create cards catalogue table")
def _create_cards_table(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS cards (
               id TEXT PRIMARY KEY,
               title TEXT NOT NULL,
               description TEXT NOT NULL DEFAULT '',
               column TEXT NOT NULL,
               position REAL NOT NULL,
               workspace TEXT,
               instance TEXT,
               goal_db TEXT,
               created REAL NOT NULL,
               updated REAL NOT NULL,
               started_at REAL,
               finished_at REAL,
               exit_status TEXT,
               error TEXT
           )"""
    )


@migrations.migration(2, "create card_history table")
def _create_card_history_table(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS card_history (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               card_id TEXT NOT NULL,
               from_column TEXT,
               to_column TEXT NOT NULL,
               reason TEXT NOT NULL,
               exit_status TEXT,
               error TEXT,
               created REAL NOT NULL
           )"""
    )


@migrations.migration(3, "index card_history by card_id")
def _index_card_history(conn):
    migrations.create_index(conn, "idx_card_history_card_id",
                            "card_history", "card_id")


@migrations.migration(4, "create card_search FTS5 index")
def _create_card_search_table(conn):
    conn.execute(
        """CREATE VIRTUAL TABLE IF NOT EXISTS card_search USING fts5(
               card_id UNINDEXED,
               source UNINDEXED,
               text
           )"""
    )


@migrations.migration(5, "create tags and card_tags tables")
def _create_tags_tables(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS tags (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               name TEXT NOT NULL UNIQUE
           )"""
    )
    # card_tags.card_id is deliberately NOT a foreign key: the store
    # deletes the card_tags rows explicitly on card deletion, and the
    # tag names themselves may outlive the cards that used them.
    conn.execute(
        """CREATE TABLE IF NOT EXISTS card_tags (
               card_id TEXT NOT NULL,
               tag_id INTEGER NOT NULL REFERENCES tags(id),
               created REAL NOT NULL,
               PRIMARY KEY (card_id, tag_id)
           )"""
    )
    migrations.create_index(conn, "idx_card_tags_tag_id",
                            "card_tags", "tag_id")


@migrations.migration(6, "create card_links table")
def _create_card_links_table(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS card_links (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               from_id TEXT NOT NULL,
               to_id TEXT NOT NULL,
               kind TEXT NOT NULL CHECK (kind IN
                   ('depends_on', 'related_to', 'blocks')),
               created REAL NOT NULL,
               UNIQUE (from_id, to_id, kind)
           )"""
    )
    # from_id/to_id are deliberately NOT foreign keys: the log-style
    # tables in this schema outlive cards. The store removes a card's
    # link rows explicitly on card deletion (BoardStore.delete_card).
    migrations.create_index(conn, "idx_card_links_from_id",
                            "card_links", "from_id")
    migrations.create_index(conn, "idx_card_links_to_id",
                            "card_links", "to_id")


@migrations.migration(7, "create card_comments table")
def _create_card_comments_table(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS card_comments (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               card_id TEXT NOT NULL,
               author TEXT NOT NULL,
               text TEXT NOT NULL,
               created REAL NOT NULL
           )"""
    )
    # card_id is deliberately NOT a foreign key: the store removes a
    # card's comment rows explicitly on card deletion
    # (BoardStore.delete_card) — comments travel with the card.
    migrations.create_index(conn, "idx_card_comments_card_id",
                            "card_comments", "card_id")


@migrations.migration(8, "create loop_config table")
def _create_loop_config_table(conn):
    # Single-row table (``id = 1``) holding the loop's instruction text.
    # The row is seeded from the global ``loopPrompt`` setting when the
    # board database is created/migrated (BoardStore construction); the
    # scheduler resolves workspace DB row -> global setting -> default.
    conn.execute(
        """CREATE TABLE IF NOT EXISTS loop_config (
               id INTEGER PRIMARY KEY,
               prompt TEXT NOT NULL DEFAULT '',
               updated REAL
           )"""
    )


@migrations.migration(1, "create goal table")
def _create_goal_table(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS goal (
               id INTEGER PRIMARY KEY,
               title TEXT NOT NULL DEFAULT '',
               body TEXT NOT NULL DEFAULT '',
               prompt TEXT NOT NULL DEFAULT ''
           )"""
    )


@migrations.migration(2, "create iterations table")
def _create_iterations_table(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS iterations (
               number INTEGER PRIMARY KEY,
               status TEXT,
               started REAL,
               finished REAL,
               steps INTEGER,
               tokens INTEGER
           )"""
    )


@migrations.migration(3, "create events table")
def _create_events_table(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS events (
               seq INTEGER PRIMARY KEY AUTOINCREMENT,
               iteration INTEGER,
               kind TEXT,
               step INTEGER,
               payload TEXT,
               created REAL
           )"""
    )


@migrations.migration(4, "create exported high-water mark table")
def _create_exported_table(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS exported (
               id INTEGER PRIMARY KEY,
               last_seq INTEGER NOT NULL DEFAULT 0
           )"""
    )


#: The board catalogue database schema (``data/board.db``).
BOARD_SCHEMA = migrations.Schema("board", [
    _create_cards_table,
    _create_card_history_table,
    _index_card_history,
    _create_card_search_table,
    _create_tags_tables,
    _create_card_links_table,
    _create_card_comments_table,
    _create_loop_config_table,
])

@migrations.migration(5, "create progress table")
def _create_progress_table(conn):
    # Single-row table (``id = 1``) holding the loop's progress record:
    # the v2 loop engine reads it for the system prompt and the model
    # updates it through the ``progress_update`` tool (goal C). The
    # filesystem (PROGRESS.md) is no longer part of the loop's progress
    # path.
    conn.execute(
        """CREATE TABLE IF NOT EXISTS progress (
               id INTEGER PRIMARY KEY,
               text TEXT NOT NULL DEFAULT '',
               updated REAL
           )"""
    )


#: The per-card goal database schema (``data/goals/goal-<id>.db``).
GOAL_SCHEMA = migrations.Schema("goal", [
    _create_goal_table,
    _create_iterations_table,
    _create_events_table,
    _create_exported_table,
    _create_progress_table,
])

migrations.register(BOARD_SCHEMA)
migrations.register(GOAL_SCHEMA)

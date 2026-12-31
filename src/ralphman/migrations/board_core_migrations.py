#!/usr/bin/env python3
"""Versioned schema migrations for the Kanban board storage databases.

All DDL for the board databases lives here, as migrations registered in
the :mod:`migrations` registry:

* ``"board"`` — the board catalogue database (``data/board.db``): the
  ``cards`` table (the Kanban catalogue), the ``features`` table (the
  feature-level work entities), the append-only ``card_history``
  movement log (also carrying feature status rows), the ``card_search``
  FTS5 index over card text, goal text, and feature text, the
  ``tags`` / ``card_tags`` card-tagging tables, the ``card_links``
  relations table, the ``card_comments`` annotation table, the
  single-row ``loop_config`` table (created by migration 8, dropped by
  migration 22 after the loop prompt collapsed to the ``loopPrompt``
  setting), and the review pipeline
  tables (``pipeline_runs``, ``pipeline_steps``, ``pipeline_events``,
  ``goal_proposals``), and the durable event queue tables
  (``events_log``, ``event_cursors``), and the
  ``watch_subscriptions`` table. Migration 25 (this module) retires
  the ``blocks`` link kind from ``card_links``.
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
  ``description``, the goal ``title`` / ``body`` of each card's goal
  database, and feature ``title`` / ``description``. FTS5 lives in one
  database while goal text lives in per-card databases, so the index is
  a single FTS table in the board database with columns
  ``(card_id, source, text)`` where ``source`` is ``card``, ``goal``,
  or ``feature`` (feature rows carry the feature id in ``card_id``).
  Triggers cannot reach across databases, so the table is kept in sync
  by explicit rebuild/refresh calls from
  :class:`ralphman.board.BoardStore` (``rebuild_search_index`` and the
  per-card / per-feature index hooks), not by DDL here.
* ``features`` holds the feature-level work entities. Its ``status``
  CHECK today is ``draft|running|reviewing|complete|archived``
  (``archived`` was added by migration 27 and ``attention`` retired by
  migration 29; ``reviewing`` is retired from the store vocabulary but
  stays in the CHECK until stranded legacy rows are remapped, see
  :mod:`ralphman.migrations.board_feature_migrations`). The store
  vocabulary is ``draft|running|complete|archived``; attention is a
  flag (``needs_attention``), not a status — a flagged feature stays
  ``running``. ``worktree_path`` is nullable and reserved for the
  future worktree-per-feature era; nothing writes it yet.
  ``cards.feature_id`` is the hard feature↔goal relation and the
  invariant is: every goal card has a feature parent. The column is
  nullable only for back-compat with rows created before the column
  existed; the invariant is enforced by ``BoardStore.create_card``
  (which requires and validates ``feature_id``) and backed up at the
  database level by the ``cards_require_feature_parent`` trigger
  (migration 18), which rejects parentless INSERTs. The one sanctioned
  exception is the done-card path: ``delete_feature`` clears
  ``feature_id`` to NULL on kept done-cards when its feature row is
  deleted (the feature is gone, the card survives) — an UPDATE the
  trigger deliberately does not cover. Pre-invariant legacy rows are
  repaired by the migration-19 backfill: non-done parentless cards are
  re-parented into a single "Unfiled goals" feature; done parentless
  cards (the sanctioned exception) stay NULL. ``feature_id`` is deliberately
  NOT a SQLite foreign key (the store enforces referential integrity
  in code, matching the schema's no-FK-on-catalogue-ids convention).
* The durable event queue lives in two tables: ``events_log``
  (the append-only producer-consumer log: autoincrement ``seq`` primary
  key, ``channel`` topic name, ``payload`` JSON text, ``created`` REAL)
  and ``event_cursors`` (per-consumer high-water marks, keyed by
  consumer name — the per-consumer cursor model, so independent
  consumers never block each other). ``events_log.created`` is indexed
  because pruning deletes by age. Chat-channel events deliberately do
  NOT go in the durable log (high-volume, UI-oriented); only the
  internal topics (``board``, ``feature-<id>``, ``pipeline.finished``,
  ``goal.transition``, ``feature.transition``) are durable — see
  :mod:`ralphman.events` for the taxonomy.
* ``watch_subscriptions`` holds the register-and-return watch
  subscriptions: one row per watch registration, keyed by
  ``(chat_id, target_kind, target_id, condition)``. ``target_kind`` /
  ``target_id`` are deliberately NOT foreign keys (the log-style
  tables in this schema outlive cards/features): expiry is evaluated
  lazily at fire time — when the dispatcher finds a pending
  subscription whose target no longer exists, it marks the row
  ``expired`` and never fires it. No deletion hooks are needed.
* Feature status changes are recorded in ``card_history`` with the
  feature id as ``card_id`` (``from_column``/``to_column`` hold the
  feature status, ``reason`` is ``create`` or ``status``). The table
  is append-only and survives deletion by design, so feature history
  outlives the feature row just like card history outlives cards.
"""

from __future__ import annotations

try:
    from . import core as migrations
except ImportError:  # loaded as a bare top-level module (ralphman/ on sys.path)
    import core as migrations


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


@migrations.migration(25, "retire the blocks link kind from card_links")
def _retire_blocks_card_links(conn):
    # The board's link kinds collapsed from three to two:
    # ``depends_on`` and ``related_to``. ``blocks`` no longer exists —
    # nothing ever consumed it for behaviour (gating and sequencing
    # read ``depends_on`` strictly) — so every ``blocks`` row is
    # deleted here. The status CHECK cannot be altered in place, so
    # the table is rebuilt with the tightened vocabulary; surviving
    # rows copy untouched (same rebuild pattern as the watch
    # status-vocabulary migration) and the indexes are recreated
    # under the same names.
    try:
        from . import helpers as _helpers
    except ImportError:  # loaded as a bare top-level module (ralphman/ on sys.path)
        import helpers as _helpers
    _helpers.rebuild_table(
        conn,
        "card_links",
        """CREATE TABLE _rebuild_card_links (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               from_id TEXT NOT NULL,
               to_id TEXT NOT NULL,
               kind TEXT NOT NULL CHECK (kind IN
                   ('depends_on', 'related_to')),
               created REAL NOT NULL,
               UNIQUE (from_id, to_id, kind)
           )""",
        """INSERT INTO _rebuild_card_links
               (id, from_id, to_id, kind, created)
           SELECT id, from_id, to_id, kind, created FROM card_links
           WHERE kind != 'blocks'""")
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

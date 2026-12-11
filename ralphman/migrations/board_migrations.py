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
  single-row ``loop_config`` table (the loop's instruction text, seeded
  from the global ``loopPrompt`` setting), and the review pipeline
  tables (``pipeline_runs``, ``pipeline_steps``, ``pipeline_events``,
  ``goal_proposals`` — goal 13), and the durable event queue tables
  (``events_log``, ``event_cursors`` — goal 27), and the
  ``watch_subscriptions`` table (goal 28);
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
* ``features`` holds the feature-level work entities (goal 10). Its
  ``status`` is one of ``draft|running|reviewing|complete|attention``;
  ``needs_attention`` is the human-in-the-loop flag (decision 6: the
  feature stays ``wip``/``running`` while flagged). ``worktree_path``
  is nullable and reserved for the future worktree-per-feature era
  (decision 5); nothing writes it yet. ``cards.feature_id`` is the
  hard feature↔goal relation (decision 2): nullable, so existing cards
  are unaffected; it is deliberately NOT a SQLite foreign key (the
  store enforces referential integrity in code, matching the schema's
  no-FK-on-catalogue-ids convention).
* The durable event queue (goal 27) lives in two tables: ``events_log``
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
  subscriptions (goal 28): one row per watch registration, keyed by
  ``(chat_id, target_kind, target_id, condition)``. ``target_kind`` /
  ``target_id`` are deliberately NOT foreign keys (the log-style
  tables in this schema outlive cards/features): expiry is evaluated
  lazily at fire time — when the dispatcher (goal 29) finds a pending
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


@migrations.migration(9, "create features table")
def _create_features_table(conn):
    # The feature-level work entities (goal 10). ``status`` is one of
    # draft|running|reviewing|complete|attention; ``needs_attention``
    # is the human-in-the-loop flag; ``worktree_path`` is nullable and
    # reserved for the future worktree-per-feature era.
    conn.execute(
        """CREATE TABLE IF NOT EXISTS features (
               id TEXT PRIMARY KEY,
               title TEXT NOT NULL,
               description TEXT NOT NULL DEFAULT '',
               status TEXT NOT NULL DEFAULT 'draft'
                   CHECK (status IN ('draft', 'running', 'reviewing',
                                     'complete', 'attention')),
               position REAL NOT NULL,
               needs_attention INTEGER NOT NULL DEFAULT 0,
               worktree_path TEXT,
               created REAL NOT NULL,
               updated REAL NOT NULL
           )"""
    )


@migrations.migration(10, "add cards.feature_id and index it")
def _add_cards_feature_id(conn):
    # The hard feature↔goal relation (decision 2): nullable, so cards
    # created before this migration are unaffected. Deliberately NOT a
    # SQLite foreign key (the store enforces referential integrity in
    # code, matching the schema's no-FK-on-catalogue-ids convention).
    migrations.add_column(conn, "cards", "feature_id", "TEXT")
    migrations.create_index(conn, "idx_cards_feature_id",
                            "cards", "feature_id")


@migrations.migration(12, "create durable event queue tables")
def _create_event_queue_tables(conn):
    # The durable event queue (goal 27). ``events_log`` is the
    # append-only producer-consumer log: every durable publish writes
    # one row (autoincrement ``seq`` is the global ordering). The
    # ``created`` index exists because pruning deletes by age.
    # ``event_cursors`` holds one high-water mark per consumer name
    # (the per-consumer cursor model): a consumer reads every row with
    # ``seq > last_seq`` and then advances its cursor; independent
    # consumers never block each other.
    conn.execute(
        """CREATE TABLE IF NOT EXISTS events_log (
               seq INTEGER PRIMARY KEY AUTOINCREMENT,
               channel TEXT NOT NULL,
               payload TEXT NOT NULL,
               created REAL NOT NULL
           )"""
    )
    migrations.create_index(conn, "idx_events_log_created",
                            "events_log", "created")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS event_cursors (
               consumer TEXT PRIMARY KEY,
               last_seq INTEGER NOT NULL DEFAULT 0,
               updated REAL
           )"""
    )


@migrations.migration(11, "create pipeline tables")
def _create_pipeline_tables(conn):
    # The review pipeline storage (goal 13). ``pipeline_runs`` is one
    # row per pipeline run over a feature (a run executes the whole
    # review pipeline); ``pipeline_steps`` is one row per step within a
    # run, carrying a snapshot of the step config (name + system prompt)
    # as it was at run time; ``pipeline_events`` is the event stream,
    # same shape as the goal database's ``events`` table plus ``run_id``
    # and ``step_id``; ``goal_proposals`` holds the consolidation
    # proposals the pipeline may produce (status
    # ``proposed|materialized|rejected``).
    conn.execute(
        """CREATE TABLE IF NOT EXISTS pipeline_runs (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               feature_id TEXT NOT NULL,
               round INTEGER NOT NULL,
               status TEXT,
               started REAL,
               finished REAL,
               outcome TEXT
           )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS pipeline_steps (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               run_id INTEGER NOT NULL,
               name TEXT NOT NULL,
               system_prompt TEXT NOT NULL,
               status TEXT,
               started REAL,
               finished REAL,
               tokens INTEGER,
               steps INTEGER,
               error TEXT
           )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS pipeline_events (
               seq INTEGER PRIMARY KEY AUTOINCREMENT,
               run_id INTEGER NOT NULL,
               step_id INTEGER,
               iteration INTEGER,
               kind TEXT,
               step INTEGER,
               payload TEXT,
               created REAL
           )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS goal_proposals (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               feature_id TEXT NOT NULL,
               run_id INTEGER NOT NULL,
               title TEXT NOT NULL,
               body TEXT NOT NULL DEFAULT '',
               rationale TEXT NOT NULL DEFAULT '',
               status TEXT NOT NULL DEFAULT 'proposed'
                   CHECK (status IN ('proposed', 'materialized',
                                     'rejected')),
               created REAL,
               materialized_card_id TEXT
           )"""
    )
    migrations.create_index(conn, "idx_pipeline_runs_feature_id",
                            "pipeline_runs", "feature_id")
    migrations.create_index(conn, "idx_pipeline_steps_run_id",
                            "pipeline_steps", "run_id")
    migrations.create_index(conn, "idx_pipeline_events_run_id",
                            "pipeline_events", "run_id")
    migrations.create_index(conn, "idx_goal_proposals_feature_id",
                            "goal_proposals", "feature_id")
    migrations.create_index(conn, "idx_goal_proposals_run_id",
                            "goal_proposals", "run_id")


@migrations.migration(13, "create watch_subscriptions table")
def _create_watch_subscriptions_table(conn):
    # The watch subscriptions table (goal 28). A watch tool
    # (``goal_watch`` today, ``feature_watch`` in goal 31) registers a
    # subscription row and returns immediately; the result arrives
    # later as an injected tool result (goal 29 dispatches, goal 30
    # delivers). Durability replaces the old blocking wait: the wait
    # is unbounded by design and survives restarts.
    #
    # ``target_kind`` selects the condition vocabulary: goals watch
    # ``done`` / ``failed`` / ``any`` (leaves ``wip``); features watch
    # ``complete`` / ``attention`` / ``left_running``. ``status`` is
    # ``pending`` until the dispatcher fires it (``fired``) or the
    # watched target is deleted (``expired`` — expiry is evaluated
    # lazily at fire time, so no deletion hooks are needed).
    # ``fired_at`` is set when the subscription fires.
    conn.execute(
        """CREATE TABLE IF NOT EXISTS watch_subscriptions (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               chat_id TEXT NOT NULL,
               target_kind TEXT NOT NULL
                   CHECK (target_kind IN ('goal', 'feature')),
               target_id TEXT NOT NULL,
               condition TEXT NOT NULL,
               status TEXT NOT NULL DEFAULT 'pending'
                   CHECK (status IN ('pending', 'fired', 'expired')),
               created REAL NOT NULL,
               fired_at REAL
           )"""
    )
    # The dispatcher looks subscriptions up by target (fire-time
    # lookup); the chat delivery path looks them up by chat.
    migrations.create_index(conn, "idx_watch_subscriptions_target",
                            "watch_subscriptions",
                            ["target_kind", "target_id"])
    migrations.create_index(conn, "idx_watch_subscriptions_chat_id",
                            "watch_subscriptions", "chat_id")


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
    _create_features_table,
    _add_cards_feature_id,
    _create_pipeline_tables,
    _create_event_queue_tables,
    _create_watch_subscriptions_table,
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

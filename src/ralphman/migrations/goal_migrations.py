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
  ``watch_subscriptions`` table;
* ``"goal"`` — the per-card goal database (``data/goals/goal-<id>.db``):
  the goal text, loop iterations, the event stream (with run
  attribution), and the exporter high-water mark.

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
  text in two columns (``title``, ``body``). A single-row design keeps
  reads/writes trivial. (The former ``prompt`` column was dead code —
  the writer always stored ``''`` — and was dropped by migration 6.)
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


@migrations.migration(6, "drop goal prompt column")
def _drop_goal_prompt_column(conn):
    # The per-card ``prompt`` column was dead code end to end: the
    # writer always stored ``''`` and the loop never read it (the real
    # system prompt is assembled from the instructions layer). SQLite
    # supports ``DROP COLUMN`` since 3.35; the guard keeps older
    # SQLite builds working (the column stays, but nothing reads it).
    row = conn.execute("SELECT sqlite_version()").fetchone()
    parts = (row[0] or "0").split(".")
    major, minor = int(parts[0]), int(parts[1])
    if (major, minor) >= (3, 35):
        conn.execute("ALTER TABLE goal DROP COLUMN prompt")


@migrations.migration(7, "add round column to progress table")
def _add_progress_round_column(conn):
    # The progress record gains a ``round`` dimension: one
    # row per review round instead of one ever-growing blob. The table
    # is rebuilt as ``progress(id, round, text, updated)`` with
    # ``(id, round)`` as the primary key — ``id`` alone can no longer
    # be the rowid alias once multiple rounds share one record. The
    # rebuild is lossless: existing rows default to round 1 and keep
    # their text verbatim; splitting blobs by ``## Round N`` headers
    # is explicitly out of scope.
    conn.execute(
        """CREATE TABLE progress_new (
               id INTEGER NOT NULL,
               round INTEGER NOT NULL DEFAULT 1,
               text TEXT NOT NULL DEFAULT '',
               updated REAL,
               PRIMARY KEY (id, round)
           )"""
    )
    conn.execute(
        """INSERT INTO progress_new (id, round, text, updated)
           SELECT id, 1, text, updated FROM progress"""
    )
    conn.execute("DROP TABLE progress")
    conn.execute("ALTER TABLE progress_new RENAME TO progress")


@migrations.migration(8, "add events.run_id column and backfill runs")
def _add_events_run_id_column(conn):
    # The event stream gains run attribution. The engine resets
    # ``iteration = 0`` at the start of every run_loop call, so within
    # a goal database each run's events form a contiguous stretch that
    # begins with an ``iteration == 1`` event and ``seq`` is monotonic.
    # The backfill walks the events ordered by ``seq``, starts a new
    # run counter at every ``iteration == 1`` boundary, and stamps the
    # counter (as ``"run-N"``, N starting at 1) onto ``run_id``.
    # NULL remains "legacy/unattributed": it only appears if an event
    # row predates the stream model (e.g. a leading event before the
    # first iteration-1 row), which the derivation cannot attribute.
    # The id is deterministic and reproducible from the data alone.
    # The ``iterations.run_id`` backfill is deliberately lossy: the
    # sink writes iteration rows with INSERT OR REPLACE keyed on the
    # iteration number, so a retry overwrites the previous run's row
    # for the same number — historical rows cannot be attributed to
    # their original run (see migration 9).
    migrations.add_column(conn, "events", "run_id", "TEXT")
    rows = conn.execute(
        "SELECT seq, iteration FROM events ORDER BY seq").fetchall()
    run = 0
    updates = []
    for seq, iteration in rows:
        if iteration == 1:
            run += 1
        if run:
            updates.append(("run-%d" % run, seq))
    conn.executemany(
        "UPDATE events SET run_id = ? WHERE seq = ?", updates)


@migrations.migration(9, "add iterations.run_id column and best-effort backfill")
def _add_iterations_run_id_column(conn):
    # Going forward ``run_id`` becomes part of the iterations row
    # identity (the keying change lands with the engine goal); for now
    # it is just the column. The backfill is best-effort and
    # deliberately lossy: iteration rows are written with
    # INSERT OR REPLACE keyed on the iteration number, so a retry run
    # that redoes iteration N overwrites the earlier run's row — the
    # original run's row is gone and cannot be recovered from the
    # data. Rule: attribute each row to the run in which that
    # iteration number was last observed (from the run-stamped
    # events). Rows for iteration numbers that appear in no event's
    # ``iteration`` column keep NULL rather than guess.
    migrations.add_column(conn, "iterations", "run_id", "TEXT")
    rows = conn.execute(
        "SELECT iteration, run_id FROM events "
        "WHERE iteration IS NOT NULL AND run_id IS NOT NULL "
        "ORDER BY seq").fetchall()
    last_run_by_iteration = {}
    for iteration, run_id in rows:
        last_run_by_iteration[iteration] = run_id
    for number, run_id in last_run_by_iteration.items():
        conn.execute(
            "UPDATE iterations SET run_id = ? WHERE number = ?",
            (run_id, number))


@migrations.migration(10, "re-key iterations on (run_id, number)")
def _rekey_iterations_by_run(conn):
    # Row identity for ``iterations`` becomes ``(run_id, number)``: the
    # engine stamps a fresh ``run_id`` on every run_loop call and the
    # sink writes/updates iteration rows keyed on that pair, so a retry
    # run's iteration rows live beside the previous run's instead of
    # replacing them. The old table declared ``number`` alone as the
    # primary key, so re-keying means rebuilding the table with the
    # composite key (a unique index on top of the old primary key
    # would not relax it). Legacy rows backfilled with ``run_id =
    # NULL`` keep distinct iteration numbers (``number`` was the
    # primary key), so they cannot collide in the new key.
    migrations.rebuild_table(
        conn, "iterations",
        "CREATE TABLE _rebuild_iterations ("
        "  run_id TEXT,"
        "  number INTEGER NOT NULL,"
        "  status TEXT,"
        "  started REAL,"
        "  finished REAL,"
        "  steps INTEGER,"
        "  tokens INTEGER,"
        "  PRIMARY KEY (run_id, number))",
        "INSERT INTO _rebuild_iterations "
        "(run_id, number, status, started, finished, steps, tokens) "
        "SELECT run_id, number, status, started, finished, steps, tokens "
        "FROM iterations ORDER BY number")


@migrations.migration(11, "drop round column from progress table")
def _drop_progress_round_column(conn):
    # The review pipeline (the progress record's only round writer) is
    # gone, so the ``round`` dimension is dropped: the table is rebuilt
    # as ``progress(id, text, updated)`` with ``id`` alone as the
    # primary key again — one row per record, the shape migration 5
    # created. The rebuild is lossless: every round-1 text carries over
    # verbatim. A stray extra-round row (round > 1) would collide on
    # the single-``id`` key, so its text is appended under a
    # ``## Round N`` header to the round-1 text — never silently
    # dropped. No production database is expected to hold such rows:
    # the review pipeline never wrote past round 1 in production.
    # Stray extra-round rows are folded into their record first, then
    # the round-1 rows copy over verbatim.
    conn.execute(
        """UPDATE progress
           SET text = text || char(10) || char(10) || (
                   SELECT GROUP_CONCAT(
                              '## Round ' || round || char(10) || char(10)
                              || text, char(10) || char(10))
                   FROM progress extra
                   WHERE extra.round <> 1 AND extra.id = progress.id
                   ORDER BY round),
               updated = (SELECT MAX(updated) FROM progress
                          WHERE id = progress.id)
           WHERE id IN (SELECT id FROM progress WHERE round <> 1)"""
    )
    migrations.rebuild_table(
        conn, "progress",
        "CREATE TABLE _rebuild_progress ("
        "  id INTEGER PRIMARY KEY,"
        "  text TEXT NOT NULL DEFAULT '',"
        "  updated REAL)",
        "INSERT INTO _rebuild_progress (id, text, updated) "
        "SELECT id, text, updated FROM progress WHERE round = 1")


#: The per-card goal database schema (``data/goals/goal-<id>.db``).
GOAL_SCHEMA = migrations.Schema("goal", [
    _create_goal_table,
    _create_iterations_table,
    _create_events_table,
    _create_exported_table,
    _create_progress_table,
    _drop_goal_prompt_column,
    _add_progress_round_column,
    _add_events_run_id_column,
    _add_iterations_run_id_column,
    _rekey_iterations_by_run,
    _drop_progress_round_column,
])

migrations.register(GOAL_SCHEMA)

#!/usr/bin/env python3
"""Board schema migrations 9-20: features, pipeline, event queue, watch.

Extracted from the board schema module (which had grown past the
repo's 500-line limit) — a mechanical move, no behavior change. The
later ``features``-table changes (the worktree columns, migration 21)
now live in
:mod:`ralphman.migrations.board_feature_migrations`. This module owns
the later board migrations:

* 9-10: the ``features`` table and ``cards.feature_id``;
* 11: the review pipeline tables (dropped by migration 23);
* 12: the durable event queue (``events_log`` / ``event_cursors``);
* 13-16: ``watch_subscriptions`` and its status/delivery columns;
* 14: ``events_log.type`` and the ``dead_letter`` table;
* 17: ``card_comments.send_to_loop``;
* 18: the ``cards_require_feature_parent`` trigger;
* 19: the parentless-card backfill into an "Unfiled goals" feature;
* 20: the stale ``loop_config`` prompt refresh.

The early board migrations (1-8) live in
:mod:`ralphman.migrations.board_core_migrations`; the ``BOARD_SCHEMA``
list combining both halves is defined in
:mod:`ralphman.migrations.board_schema_migrations`, which also
re-exports this module's public names (``UNFILED_FEATURE_TITLE`` and
the migration functions) so existing importers keep working.

Conventions
-----------

* Never edit a shipped migration: a schema change is a new migration
  appended below (bump the version, add the function, add it to the
  schema's list in ``board_schema_migrations``).
* Migration bodies use ``CREATE TABLE IF NOT EXISTS`` so that databases
  created by older bootstrap code (which left ``user_version`` at 0) are
  stamped by migration 0001 with no schema change — for databases whose
  schema already matches, the migration is a no-op schema-wise.

Design notes
------------

* ``features`` holds the feature-level work entities. Its ``status`` is
  one of ``draft|running|reviewing|complete|attention``;
  ``needs_attention`` is the human-in-the-loop flag (the feature stays
  ``wip``/``running`` while flagged). ``worktree_path``, ``branch``,
  and ``base_sha`` are nullable and describe the feature's git
  worktree; the Phase 5 feature-coordinator hooks write them when a
  feature's worktree is created (rows predating the columns keep
  ``NULL``). ``cards.feature_id`` is the hard feature-goal relation and the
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
  cards (the sanctioned exception) stay NULL. ``feature_id`` is
  deliberately NOT a SQLite foreign key (the store enforces
  referential integrity in code, matching the schema's no-FK-on-
  catalogue-ids convention).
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
* The durable event queue carries the event type in its own column:
  ``events_log.type`` names the specific event (the same value the
  in-memory bus carries), so durable-row consumers never have to guess
  the payload shape. Pre-migration rows keep ``NULL``; readers fall
  back to ``payload["type"]`` (the producer-side stamping) for those.
  ``dead_letter`` holds the rows a consumer failed to handle past the
  retry bound: one row per ``(consumer, seq)`` with the original
  channel/type/payload, the failure count, and the last error — the
  poison-row escape hatch that lets the consumer cursor advance past a
  row it can never handle.
* ``watch_subscriptions`` holds the register-and-return watch
  subscriptions: one row per watch registration, keyed by
  ``(chat_id, target_kind, target_id, condition)``. ``target_kind`` /
  ``target_id`` are deliberately NOT foreign keys (the log-style tables
  in this schema outlive cards/features): expiry is evaluated lazily at
  fire time — when the dispatcher finds a pending subscription whose
  target no longer exists, it marks the row ``expired`` and never fires
  it. No deletion hooks are needed.
* Feature status changes are recorded in ``card_history`` with the
  feature id as ``card_id`` (``from_column``/``to_column`` hold the
  feature status, ``reason`` is ``create`` or ``status``). The table is
  append-only and survives deletion by design, so feature history
  outlives the feature row just like card history outlives cards.
"""

from __future__ import annotations

import time
import uuid

try:
    from . import core as migrations
except ImportError:  # loaded as a bare top-level module (ralphman/ on sys.path)
    import core as migrations


@migrations.migration(9, "create features table")
def _create_features_table(conn):
    # The feature-level work entities. ``status`` is one of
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
    # The hard feature-goal relation. The column is added nullable for
    # back-compat with rows created before this migration; the
    # invariant (every goal card has a feature parent) is enforced by
    # ``BoardStore.create_card`` and backed up by the
    # ``cards_require_feature_parent`` trigger added in migration 18.
    # Deliberately NOT a SQLite foreign key (the store enforces
    # referential integrity in code, matching the schema's
    # no-FK-on-catalogue-ids convention).
    migrations.add_column(conn, "cards", "feature_id", "TEXT")
    migrations.create_index(conn, "idx_cards_feature_id",
                            "cards", "feature_id")


@migrations.migration(12, "create durable event queue tables")
def _create_event_queue_tables(conn):
    # The durable event queue. ``events_log`` is the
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
    # The review pipeline storage. (Retired: the review pipeline was
    # removed from the system; this migration stays registered for the
    # step-up history and migration 23 in board_drop_migrations drops
    # the tables.) ``pipeline_runs`` is one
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


@migrations.migration(14, "add events_log.type and create dead_letter")
def _add_event_type_and_dead_letter(conn):
    # Message parity: the durable row carries the event type
    # in its own column (the in-memory bus already does), so consumers
    # never have to guess the payload shape. Additive and nullable:
    # existing rows keep ``NULL`` and readers fall back to
    # ``payload["type"]`` (the producer-side stamping).
    migrations.add_column(conn, "events_log", "type", "TEXT")
    # Ack contract: a row a consumer failed to handle past the
    # retry bound lands here (with the failure count and the last
    # error) and the consumer's cursor advances past it. One row per
    # ``(consumer, seq)``: the dead letter is keyed by the source row,
    # not by a new sequence.
    conn.execute(
        """CREATE TABLE IF NOT EXISTS dead_letter (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               consumer TEXT NOT NULL,
               seq INTEGER NOT NULL,
               channel TEXT NOT NULL,
               type TEXT,
               payload TEXT NOT NULL,
               attempts INTEGER NOT NULL DEFAULT 0,
               error TEXT,
               created REAL NOT NULL,
               UNIQUE (consumer, seq)
           )"""
    )
    migrations.create_index(conn, "idx_dead_letter_consumer",
                            "dead_letter", "consumer")


@migrations.migration(13, "create watch_subscriptions table")
def _create_watch_subscriptions_table(conn):
    # The watch subscriptions table. A watch tool
    # (``goal_watch`` today, ``feature_watch`` later) registers a
    # subscription row and returns immediately; the result arrives
    # later as an injected tool result (the dispatcher dispatches, the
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


@migrations.migration(15, "add cancelled status to watch_subscriptions")
def _add_cancelled_status(conn):
    # The cancel-watch escape hatch: a pending subscription the user
    # cancelled (cancel-watch endpoint, chat deletion, or the sweep's
    # orphan backstop) is marked ``cancelled`` and never fires. The
    # status CHECK constraint cannot be altered in place, so the table
    # is rebuilt with the extended vocabulary; existing rows copy
    # untouched (their statuses are all in the old vocabulary) and the
    # indexes are recreated under the same names.
    try:
        from . import helpers as _helpers
    except ImportError:  # loaded as a bare top-level module (ralphman/ on sys.path)
        import helpers as _helpers
    _helpers.rebuild_table(
        conn,
        "watch_subscriptions",
        """CREATE TABLE _rebuild_watch_subscriptions (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               chat_id TEXT NOT NULL,
               target_kind TEXT NOT NULL
                   CHECK (target_kind IN ('goal', 'feature')),
               target_id TEXT NOT NULL,
               condition TEXT NOT NULL,
               status TEXT NOT NULL DEFAULT 'pending'
                   CHECK (status IN ('pending', 'fired', 'expired',
                                     'cancelled')),
               created REAL NOT NULL,
               fired_at REAL
           )""",
        """INSERT INTO _rebuild_watch_subscriptions
               (id, chat_id, target_kind, target_id, condition, status,
                created, fired_at)
           SELECT id, chat_id, target_kind, target_id, condition, status,
                  created, fired_at FROM watch_subscriptions""")
    migrations.create_index(conn, "idx_watch_subscriptions_target",
                            "watch_subscriptions",
                            ["target_kind", "target_id"])
    migrations.create_index(conn, "idx_watch_subscriptions_chat_id",
                            "watch_subscriptions", "chat_id")


@migrations.migration(16, "add call_id and delivered_at to watch_subscriptions")
def _add_watch_delivery_columns(conn):
    # The delivery-record columns. ``call_id`` is the id of the watch
    # tool call that created the subscription (dispatch context, not a
    # model-supplied argument): the delivery replay scans the chat's
    # message array for a tool result answering that call. ``delivered_at``
    # is the recorded delivery marker, set when the notification result
    # has been appended to the chat. Both are nullable: existing rows
    # keep ``NULL`` and the replay falls back to scanning the chat for
    # the result (by call_id, or by inferring the call from the
    # subscription's target when ``call_id`` is not recorded).
    migrations.add_column(conn, "watch_subscriptions", "call_id", "TEXT")
    migrations.add_column(conn, "watch_subscriptions", "delivered_at",
                          "REAL")


@migrations.migration(17, "add card_comments.send_to_loop")
def _add_comment_send_to_loop(conn):
    # The "send to loop" flag: whether a comment is injected into the
    # goal's future loop iterations (default on). ``card_comments`` is
    # append-only by design; this mutable flag column is a deliberate
    # exception — the comment text itself is never updated or deleted,
    # only the flag flips.
    migrations.add_column(conn, "card_comments", "send_to_loop",
                          "INTEGER NOT NULL DEFAULT 1")


@migrations.migration(18, "reject parentless card inserts")
def _reject_parentless_card_inserts(conn):
    # DB-level backstop: every goal card must have a feature parent.
    # ``BoardStore.create_card`` already requires ``feature_id`` and
    # validates it against the ``features`` table; this trigger catches
    # raw SQL inserts that bypass the store.
    #
    # Why a trigger instead of NOT NULL: the schema deliberately has no
    # foreign keys on catalogue ids and enforces relations in code (see
    # the module design notes); a NOT NULL column would require a full
    # table rebuild and would also forbid the sanctioned exception
    # below. A trigger enforces the invariant at insert time without
    # touching the table definition.
    #
    # INSERT only, deliberately: ``delete_feature`` clears
    # ``feature_id`` to NULL on kept done-cards when its feature row is
    # deleted (the sanctioned done-card exception — the feature is gone,
    # the card survives). That is an UPDATE, which this trigger does
    # not cover; covering UPDATEs would break that path.
    conn.execute(
        """CREATE TRIGGER cards_require_feature_parent
           BEFORE INSERT ON cards
           WHEN NEW.feature_id IS NULL
           BEGIN
               SELECT RAISE(ABORT,
                   'cards.feature_id is required: every goal must have '
                   || 'a feature parent');
           END"""
    )


#: The title of the feature the parentless-card backfill (migration 19)
#: creates. Kept as a module constant so the migration and its tests
#: agree on the name without a magic string.
UNFILED_FEATURE_TITLE = "Unfiled goals"


@migrations.migration(19, "backfill parentless cards into an Unfiled goals feature")
def _backfill_parentless_cards(conn):
    # One-time store-level repair, shipped as a migration so every
    # existing database converges on the feature-parent invariant
    # (every goal card has a feature parent) without operator action.
    #
    # Scope: non-done parentless cards (backlog/todo/wip/failed) —
    # these violate the invariant and are re-parented into a single
    # clearly-named feature so no work is lost. Done parentless cards
    # are the sanctioned ``delete_feature`` NULL-clearing exception
    # (the feature is gone, the card survives) and stay NULL; the
    # migration-18 trigger covers INSERT only, so they are unaffected.
    #
    # Idempotent: the feature is created only when parentless non-done
    # cards exist, and the re-parenting UPDATE only matches rows with
    # ``feature_id IS NULL``, so re-running is a no-op.
    rows = conn.execute(
        "SELECT COUNT(*) FROM cards WHERE feature_id IS NULL "
        "AND column != 'done'").fetchone()
    if not rows[0]:
        return
    feature_id = uuid.uuid4().hex
    now = time.time()
    position = conn.execute(
        "SELECT COALESCE(MAX(position), 0.0) + 1.0 FROM features").fetchone()[0]
    conn.execute(
        "INSERT INTO features (id, title, description, status, position, "
        "needs_attention, created, updated) "
        "VALUES (?, ?, ?, 'draft', ?, 0, ?, ?)",
        (feature_id, UNFILED_FEATURE_TITLE,
         "Backfill feature: cards that predate the feature-parent "
         "invariant were re-parented here.", position, now, now))
    # Mirror the store's feature-create bookkeeping: one history row
    # (reason ``create``) and one search-index row.
    conn.execute(
        "INSERT INTO card_history (card_id, from_column, to_column, "
        "reason, exit_status, error, created) "
        "VALUES (?, NULL, 'draft', 'create', NULL, NULL, ?)",
        (feature_id, now))
    conn.execute(
        "INSERT INTO card_search (card_id, source, text) "
        "VALUES (?, 'feature', ?)",
        (feature_id, UNFILED_FEATURE_TITLE))
    conn.execute(
        "UPDATE cards SET feature_id = ? "
        "WHERE feature_id IS NULL AND column != 'done'",
        (feature_id,))


@migrations.migration(20, "refresh a stale loop_config prompt")
def _refresh_stale_loop_prompt(conn):
    # The loop's instruction text lives in the single-row ``loop_config``
    # table, seeded from the ``loopPrompt`` default. A row still holding
    # a shipped default verbatim is not user prose: it is refreshed to
    # the current default so every database converges without operator
    # action. Genuinely customised rows never match and are untouched.
    # The body (stale-text lookup + refresh) lives in the extracted
    # module below; every failure is a no-op so a board open never fails
    # over prompt text.
    try:
        try:
            from . import board_config_prompts
        except ImportError:
            import board_config_prompts
        board_config_prompts.refresh_stale_loop_prompt(conn)
    except Exception:
        return

#!/usr/bin/env python3
"""Board schema migrations for feature-level additions.

Holds the later feature-related schema changes (the board catalogue
database, ``data/board.db``), split out of
:mod:`ralphman.migrations.board_late_migrations` when that module grew
past the repo's 500-line limit. The earlier board migrations live in
:mod:`ralphman.migrations.board_core_migrations` (1-8) and
:mod:`ralphman.migrations.board_late_migrations` (9-20); the
``BOARD_SCHEMA`` list combining every half is defined in
:mod:`ralphman.migrations.board_schema_migrations`.

Conventions
-----------

* Never edit a shipped migration: a schema change is a new migration
  appended below (bump the version, add the function, add it to the
  schema's list in ``board_schema_migrations``).

Design notes
------------

* ``features`` (catalogue database) carries the worktree triple:
  ``worktree_path`` (migration 9) plus ``branch`` and ``base_sha``
  (migration 21, this module). All three are nullable and together
  describe the feature's git worktree: the branch checked out for the
  feature's worktree and the commit the worktree branched from. The
  Phase 5 feature-coordinator hooks write them when a feature's
  worktree is created; rows predating the columns keep ``NULL``.
* ``feature_links`` (catalogue database) is the feature-level
  counterpart of ``card_links`` (migration 6): the same
  ``(from_id, to_id, kind, created)`` relation shape, keyed on
  FEATURE ids. It is deliberately a separate table, not a kind of
  ``card_links``: the two tables' id namespaces are disjoint (feature
  ids vs. card ids), and mixing them in one table would make every
  join a namespace guess. Migration 26 (this module) retires the
  ``blocks`` link kind from ``feature_links``: the link kinds
  collapsed to ``depends_on`` / ``related_to``.
* Migration 27 (this module) extends the ``features.status`` CHECK
  with ``archived``: an archived feature disappears from the board
  columns and is reachable only through the paged archived listing.
  The CHECK cannot be altered in place, so the table is rebuilt (the
  same rebuild pattern as the link-kind retirements). The rebuilt
  vocabulary stays deliberately loose — ``reviewing`` remains in the
  CHECK (a retired status the store no longer writes, but pre-remap
  databases may still hold stranded rows until the coordinator's
  startup remap rewrites them, and those rows must survive the
  rebuild without a CHECK violation).
* Migration 28 (this module) adds the nullable ``detail`` column to
  ``card_history``: a per-row JSON object for extras the fixed columns
  cannot express. The ``worktree_created`` feature-history rows carry
  ``{"branch": ..., "worktree_path": ...}``; every other row kind keeps
  ``NULL``.
* Migration 29 (this module) retires the ``attention`` status from the
  ``features.status`` CHECK: every existing ``attention`` row is
  remapped to ``running`` and the rebuilt CHECK no longer lists it
  (``reviewing`` stays — it is retired from the store vocabulary but
  pre-remap databases may still hold stranded rows until the
  coordinator's startup remap rewrites them). Feature attention is a
  flag (``needs_attention``), not a status.
"""

from __future__ import annotations

try:
    from . import core as migrations
except ImportError:  # loaded as a bare top-level module (ralphman/ on sys.path)
    import core as migrations


@migrations.migration(21, "add features.branch and features.base_sha")

def _add_feature_worktree_columns(conn):
    # The worktree triple on ``features`` (catalogue database):
    # ``worktree_path`` (migration 9) plus the two new columns.
    # ``branch`` is the git branch checked out for the feature's
    # worktree; ``base_sha`` is the commit the worktree branched from.
    # Both are nullable — existing rows keep ``NULL`` — and are written
    # by the Phase 5 feature-coordinator hooks when a feature's
    # worktree is created.
    # Idempotent on purpose: a database can be rewound and re-migrated
    # (the refresh-migration idempotency test does exactly that), and a
    # plain ADD COLUMN would fail on the second pass.
    existing = {r[1] for r in conn.execute(
        "PRAGMA table_info(features)").fetchall()}
    if "branch" not in existing:
        migrations.add_column(conn, "features", "branch", "TEXT")
    if "base_sha" not in existing:
        migrations.add_column(conn, "features", "base_sha", "TEXT")


@migrations.migration(24, "create feature_links table")
def _create_feature_links_table(conn):
    # The feature-level relations table (catalogue database): the same
    # shape as ``card_links`` (migration 6), keyed on feature ids.
    # Deliberately NOT merged into ``card_links``: the two tables' id
    # namespaces (feature ids vs. card ids) are disjoint, and one
    # shared table would make every join a namespace guess.
    # ``from_id`` / ``to_id`` are deliberately NOT foreign keys, the
    # same no-FK-on-catalogue-ids convention as ``card_links``: the
    # store removes a feature's link rows explicitly on feature
    # deletion, and a link whose target feature no longer exists
    # simply resolves to ``(deleted)``.
    conn.execute(
        """CREATE TABLE IF NOT EXISTS feature_links (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               from_id TEXT NOT NULL,
               to_id TEXT NOT NULL,
               kind TEXT NOT NULL CHECK (kind IN
                   ('depends_on', 'related_to', 'blocks')),
               created REAL NOT NULL,
               UNIQUE (from_id, to_id, kind)
           )"""
    )
    # IF NOT EXISTS so a database rewound past this migration (user_version
    # rolled back while the objects remain) re-applies it without failing;
    # the table create above already follows the same idempotent shape.
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_feature_links_from_id "
        "ON feature_links (from_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_feature_links_to_id "
        "ON feature_links (to_id)"
    )


@migrations.migration(26, "retire the blocks link kind from feature_links")
def _retire_blocks_feature_links(conn):
    # The feature-level counterpart of the ``card_links`` rebuild:
    # the link kinds collapsed from three to two (``depends_on`` and
    # ``related_to``), nothing ever consumed ``blocks`` for behaviour,
    # so every ``blocks`` row is deleted. The CHECK cannot be altered
    # in place, so the table is rebuilt with the tightened vocabulary
    # (same rebuild pattern as the card_links rebuild) and the
    # indexes are recreated under the same names.
    try:
        from . import helpers as _helpers
    except ImportError:  # loaded as a bare top-level module (ralphman/ on sys.path)
        import helpers as _helpers
    _helpers.rebuild_table(
        conn,
        "feature_links",
        """CREATE TABLE _rebuild_feature_links (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               from_id TEXT NOT NULL,
               to_id TEXT NOT NULL,
               kind TEXT NOT NULL CHECK (kind IN
                   ('depends_on', 'related_to')),
               created REAL NOT NULL,
               UNIQUE (from_id, to_id, kind)
           )""",
        """INSERT INTO _rebuild_feature_links
               (id, from_id, to_id, kind, created)
           SELECT id, from_id, to_id, kind, created FROM feature_links
           WHERE kind != 'blocks'""")
    conn.execute(
        "CREATE INDEX idx_feature_links_from_id "
        "ON feature_links (from_id)"
    )
    conn.execute(
        "CREATE INDEX idx_feature_links_to_id "
        "ON feature_links (to_id)"
    )


@migrations.migration(27, "extend features.status with archived")
def _add_archived_feature_status(conn):
    # Extend the ``features.status`` CHECK with ``archived``: an
    # archived feature disappears from the board columns and is
    # reachable only through the paged archived listing. The CHECK
    # cannot be altered in place, so the table is rebuilt with the
    # extended vocabulary (the same rebuild pattern as the
    # link-kind retirements). ``reviewing`` stays in the CHECK
    # deliberately: it is a retired status the store no longer
    # writes, but pre-remap databases may hold stranded rows until
    # the coordinator's startup remap rewrites them — those rows
    # must survive the rebuild without a CHECK violation. Every
    # other column keeps its migration-9/21 definition.
    try:
        from . import helpers as _helpers
    except ImportError:  # loaded as a bare top-level module (ralphman/ on sys.path)
        import helpers as _helpers
    _helpers.rebuild_table(
        conn,
        "features",
        """CREATE TABLE _rebuild_features (
               id TEXT PRIMARY KEY,
               title TEXT NOT NULL,
               description TEXT NOT NULL DEFAULT '',
               status TEXT NOT NULL DEFAULT 'draft'
                   CHECK (status IN ('draft', 'running', 'reviewing',
                                     'complete', 'attention', 'archived')),
               position REAL NOT NULL,
               needs_attention INTEGER NOT NULL DEFAULT 0,
               worktree_path TEXT,
               created REAL NOT NULL,
               updated REAL NOT NULL,
               branch TEXT,
               base_sha TEXT
           )""",
        """INSERT INTO _rebuild_features
               (id, title, description, status, position,
                needs_attention, worktree_path, created, updated,
                branch, base_sha)
           SELECT id, title, description, status, position,
                  needs_attention, worktree_path, created, updated,
                  branch, base_sha
           FROM features""")


@migrations.migration(28, "add card_history.detail")

def _add_history_detail_column(conn):
    # ``card_history.detail`` (catalogue database): a nullable JSON
    # object carrying per-row extras the fixed columns cannot express.
    # The first consumer is the feature ``worktree_created`` history
    # row, whose detail holds ``{"branch": ..., "worktree_path": ...}``
    # (one row per successful worktree-creation episode). Existing
    # rows keep ``NULL``.
    # Idempotent on purpose (the same rewind-and-remigrate tolerance as
    # migration 21): a plain ADD COLUMN would fail on a second pass.
    existing = {r[1] for r in conn.execute(
        "PRAGMA table_info(card_history)").fetchall()}
    if "detail" not in existing:
        migrations.add_column(conn, "card_history", "detail", "TEXT")


@migrations.migration(29, "retire the attention feature status")
def _retire_attention_feature_status(conn):
    # Retire ``attention`` from the ``features.status`` CHECK
    # (catalogue database): feature attention is a flag
    # (``needs_attention``), never a status. Every existing
    # ``attention`` row is remapped to ``running`` first (the settled
    # rule: the work presumably remains), then the table is rebuilt
    # without ``attention`` in the CHECK (same rebuild pattern as the
    # archived-status extension). ``reviewing`` stays in the CHECK
    # deliberately: it is a retired status the store no longer
    # writes, but pre-remap databases may hold stranded rows until
    # the coordinator's startup remap rewrites them — those rows
    # must survive the rebuild without a CHECK violation.
    conn.execute(
        "UPDATE features SET status = 'running' WHERE status = 'attention'")
    try:
        from . import helpers as _helpers
    except ImportError:  # loaded as a bare top-level module (ralphman/ on sys.path)
        import helpers as _helpers
    _helpers.rebuild_table(
        conn,
        "features",
        """CREATE TABLE _rebuild_features (
               id TEXT PRIMARY KEY,
               title TEXT NOT NULL,
               description TEXT NOT NULL DEFAULT '',
               status TEXT NOT NULL DEFAULT 'draft'
                   CHECK (status IN ('draft', 'running', 'reviewing',
                                     'complete', 'archived')),
               position REAL NOT NULL,
               needs_attention INTEGER NOT NULL DEFAULT 0,
               worktree_path TEXT,
               created REAL NOT NULL,
               updated REAL NOT NULL,
               branch TEXT,
               base_sha TEXT
           )""",
        """INSERT INTO _rebuild_features
               (id, title, description, status, position,
                needs_attention, worktree_path, created, updated,
                branch, base_sha)
           SELECT id, title, description, status, position,
                  needs_attention, worktree_path, created, updated,
                  branch, base_sha
           FROM features""")

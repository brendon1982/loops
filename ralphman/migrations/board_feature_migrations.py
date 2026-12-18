#!/usr/bin/env python3
"""Board schema migration for the feature worktree columns.

Holds the later ``features``-table schema changes (the board catalogue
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

#!/usr/bin/env python3
"""Board schema migrations for table drops.

A small sibling module (like :mod:`ralphman.migrations.board_feature_migrations`)
holding board catalogue migrations whose subject is removing a table
that earlier migrations created.

Board migration 22 drops the ``loop_config`` table (catalogue database
``data/board.db``): the loop's instruction text collapsed to the
single ``loopPrompt`` setting in ``settings.json``, so the DB shadow
row is no longer read or written. Migration 20 (the stale-prompt
refresh) stays registered — migrations are append-only — and its
body no-ops once the table is gone.
"""

from __future__ import annotations

try:
    from . import core as migrations
except ImportError:  # loaded as a bare top-level module (ralphman/ on sys.path)
    import core as migrations


@migrations.migration(22, "drop the loop_config table")
def _drop_loop_config_table(conn):
    # The single-row ``loop_config`` table lived in the catalogue
    # database (``data/board.db``). The loop prompt's single source of
    # truth is now the ``loopPrompt`` setting in ``settings.json``; the
    # shadow row is dropped so an old prompt text can never shadow a
    # settings edit again. ``IF EXISTS`` keeps fresh databases (which
    # never see this table's content) and rewound/re-migrated
    # databases safe.
    conn.execute("DROP TABLE IF EXISTS loop_config")

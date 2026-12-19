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

Board migration 23 drops the retired review-pipeline tables
(``pipeline_runs``, ``pipeline_steps``, ``pipeline_events``,
``goal_proposals``, plus their indexes) from the same catalogue
database: the review pipeline was removed from the system, so no
production code reads or writes these tables anymore. Migration 11
(creating them) stays registered — migrations are append-only — and
its body still runs harmlessly on step-ups; migration 23 removes the
tables afterwards on every path.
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


@migrations.migration(23, "drop the retired pipeline tables")
def _drop_pipeline_tables(conn):
    # The review-pipeline storage lived in the catalogue database
    # (``data/board.db``). The review pipeline was removed from the
    # system, so these tables have no readers or writers left; they
    # are dropped so existing databases do not carry dead storage.
    # ``IF EXISTS`` keeps fresh databases (where migration 11 just
    # created them, so the tables exist) and rewound/re-migrated
    # databases safe. Dropping a table removes its indexes with it,
    # so no separate ``DROP INDEX`` is needed.
    conn.execute("DROP TABLE IF EXISTS pipeline_runs")
    conn.execute("DROP TABLE IF EXISTS pipeline_steps")
    conn.execute("DROP TABLE IF EXISTS pipeline_events")
    conn.execute("DROP TABLE IF EXISTS goal_proposals")

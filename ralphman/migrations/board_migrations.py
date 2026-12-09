#!/usr/bin/env python3
"""Versioned schema migrations for the Kanban board storage databases.

All DDL for the board databases lives here, as migrations registered in
the :mod:`migrations` registry:

* ``"board"`` — the board catalogue database (``data/board.db``): the
  ``cards`` table (the Kanban catalogue) and the append-only
  ``card_history`` movement log;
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
])

#: The per-card goal database schema (``data/goals/goal-<id>.db``).
GOAL_SCHEMA = migrations.Schema("goal", [
    _create_goal_table,
    _create_iterations_table,
    _create_events_table,
    _create_exported_table,
])

migrations.register(BOARD_SCHEMA)
migrations.register(GOAL_SCHEMA)

#!/usr/bin/env python3
"""Shared helpers for the ralphman.migrations test modules.

These builders and dump utilities are used by the per-area migration
test modules (registry mechanics, migrate/upgrade paths, schema-change
helpers, package surface).
"""

from __future__ import annotations

# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401
from ralphman.migrations import Schema, migration


def _schema_with_three_migrations():
    """A small schema: v1 creates a table, v2 adds a column, v3 adds an index."""

    @migration(1, "create widgets table")
    def _v1(conn):
        conn.execute("CREATE TABLE widgets (id INTEGER PRIMARY KEY, name TEXT)")

    @migration(2, "add price column")
    def _v2(conn):
        conn.execute("ALTER TABLE widgets ADD COLUMN price REAL")

    @migration(3, "index widget name")
    def _v3(conn):
        conn.execute("CREATE INDEX idx_widgets_name ON widgets (name)")

    return Schema("widgets-test", [_v1, _v2, _v3])


def _schema_with_failing_migration():
    """v1 succeeds; v2 raises halfway through, after a successful DDL."""

    @migration(1, "create things table")
    def _v1(conn):
        conn.execute("CREATE TABLE things (id INTEGER PRIMARY KEY)")

    @migration(2, "bad migration")
    def _v2(conn):
        conn.execute("ALTER TABLE things ADD COLUMN a TEXT")
        raise RuntimeError("boom")

    return Schema("things-test", [_v1, _v2])


def _dump(conn):
    """A comparable dump of sqlite_master (schema state)."""
    rows = conn.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name"
    ).fetchall()
    return rows


def _user_version(conn):
    return conn.execute("PRAGMA user_version").fetchone()[0]

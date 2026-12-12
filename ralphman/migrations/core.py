#!/usr/bin/env python3
"""Core migration mechanism for RalphMan's stdlib-only SQLite migrations.

This module (split out of the former ``registry.py`` monolith) provides
the core migration mechanism:

* :class:`Migration` — one versioned schema change (a version number, a
  description, and a callable receiving an open ``sqlite3.Connection``);
* :class:`Schema` — a named, ordered collection of migrations with
  ``current_version()`` / ``migrate()``;
* :func:`register` / :func:`get_schema` — a registry mapping schema names
  (e.g. ``"chats"``, ``"chat-messages"``) to :class:`Schema` objects, so
  each store can declare which schema it owns.

Design notes / correctness properties
-------------------------------------

* **Atomicity per migrate() call**: all pending migrations and their
  ``user_version`` bumps run inside a single transaction. SQLite DDL is
  transactional, so a failure mid-migration leaves the database exactly
  at the previous version. On failure a :class:`MigrationError` is raised
  naming the failing migration and stating the database is intact.
  Batching also means a fresh database pays one commit (one fsync) per
  file instead of one per migration — card creation migrates a new
  per-goal database on every ``create_card``, so the difference is
  measurable.
* **``BEGIN IMMEDIATE``**: the server and feeder are separate processes
  that can open the same databases. The write lock is acquired at
  transaction start (with a connect timeout) so two processes racing to
  migrate produce one winner and one waiter, not a lock deadlock.
* **Ahead-of-code detection**: if a database's ``user_version`` is higher
  than the latest known migration, migration fails loudly. The codebase
  does not support rollbacks and the tool says so.
* **Idempotent**: ``migrate()`` on an already-current database is a no-op.
* **Fresh databases run all migrations from 0** — there is no separate
  "current schema snapshot", so the fresh-build path and the upgrade path
  converge.
* **Linear, forward-only, append-only**: no down migrations, no
  branching. **Never edit a shipped migration** — a bad one is fixed by
  appending a new migration, never by rewriting history.

How to add a migration
----------------------

1. Append a new :class:`Migration` (via the :func:`migration` decorator)
   with the next version number to the relevant :class:`Schema`'s list
   in the module that owns it (e.g. ``chat_migrations.py``). Versions
   are strictly increasing; the schema sorts by version, so declaration
   order does not matter.
2. Write the schema change using the helper functions in
   :mod:`ralphman.migrations.helpers` rather than hand-rolled DDL where
   a helper exists.
3. Add a step-up test in ``tests/test_migrations_upgrade.py`` (or the owning
   module's test file) that migrates from the previous version and
   checks the resulting schema.

Fresh databases run all migrations from 0 — there is no separate schema
snapshot, so the fresh-build path and the upgrade path always converge.

Registered schemas
------------------

* ``"chats"`` — the catalogue database, ``data/chats.db``;
* ``"chat-messages"`` — the per-chat message database,
  ``data/chats/chat-<id>.db``.

(Both are registered by ``chat_migrations.py``; look it up with
:func:`get_schema`.)

Usage::

    from ralphman import migrations

    @migrations.migration(1, "create catalogue table")
    def _create_catalogue(conn):
        conn.execute("CREATE TABLE chats (id TEXT PRIMARY KEY, title TEXT)")

    schema = migrations.Schema("chats", [_create_catalogue])
    migrations.register(schema)

    conn = migrations.connect(path)          # autocommit + timeout
    schema.migrate(conn)                     # bring the db up to date
"""

from __future__ import annotations

import sqlite3

# Default connect timeout (seconds) used by :func:`connect`. The server
# and feeder are separate processes that may open the same database; the
# timeout makes a racing migrator wait for the write lock instead of
# failing immediately.
DEFAULT_TIMEOUT = 30.0


class MigrationError(Exception):
    """Raised when a migration cannot be applied.

    Subclasses distinguish the two failure modes:

    * :class:`AheadOfCodeError` — the database is newer than the code;
    * :class:`MigrationFailure` — a migration raised; the database is
      intact at the previous version.
    """


class AheadOfCodeError(MigrationError):
    """The database's ``user_version`` is newer than the latest migration."""


class MigrationFailure(MigrationError):
    """A migration raised; the database was rolled back and is intact."""


class Migration:
    """A single versioned schema change.

    Attributes:
        version: strictly positive integer version number.
        description: short human-readable summary.
        func: callable receiving an open ``sqlite3.Connection``.
    """

    __slots__ = ("version", "description", "func")

    def __init__(self, version: int, description: str, func):
        if not isinstance(version, int) or isinstance(version, bool):
            raise TypeError("migration version must be an int, got %r" % (version,))
        if version < 1:
            raise ValueError("migration version must be >= 1, got %d" % version)
        if not callable(func):
            raise TypeError("migration %d must have a callable body" % version)
        self.version = version
        self.description = description
        self.func = func

    def __repr__(self):
        return "Migration(%d, %r)" % (self.version, self.description)


def migration(version: int, description: str):
    """Decorator turning a function into a :class:`Migration`.

    ::

        @migration(1, "create chats table")
        def _v1(conn):
            conn.execute("CREATE TABLE chats (...)")
    """

    def decorate(func):
        return Migration(version, description, func)

    return decorate


class Schema:
    """A named, ordered collection of migrations.

    Migrations must have strictly increasing versions; the list is sorted
    by version at construction so declaration order does not matter.
    """

    def __init__(self, name: str, migrations):
        self.name = name
        ordered = sorted(migrations, key=lambda m: m.version)
        seen = {}
        for m in ordered:
            if m.version in seen:
                raise ValueError(
                    "schema %r has duplicate migration version %d" % (name, m.version)
                )
            seen[m.version] = m
        self.migrations = ordered

    @property
    def latest_version(self) -> int:
        """The highest version this schema knows about (0 if empty)."""
        return self.migrations[-1].version if self.migrations else 0

    def current_version(self, conn: sqlite3.Connection) -> int:
        """Return the database's current schema version (``PRAGMA user_version``)."""
        row = conn.execute("PRAGMA user_version").fetchone()
        return int(row[0])

    def migrate(self, conn: sqlite3.Connection) -> None:
        """Apply every migration newer than the current version, in order.

        Idempotent: on an already-current database this is a no-op. All
        pending migrations and their ``user_version`` bumps run in a
        single ``BEGIN IMMEDIATE`` transaction; on failure the
        transaction is rolled back and a :class:`MigrationFailure` is
        raised naming the failing migration. The database is left intact
        at the previous version.

        Raises:
            AheadOfCodeError: if the database is newer than this schema.
            MigrationFailure: if a migration raises (database intact).
        """
        current = self.current_version(conn)
        latest = self.latest_version
        if current > latest:
            raise AheadOfCodeError(
                "schema %r: database is at version %d but this code only knows "
                "migrations up to version %d; the database was created by newer "
                "code. Rollbacks are not supported — upgrade the code."
                % (self.name, current, latest)
            )
        pending = [m for m in self.migrations if m.version > current]
        if not pending:
            return
        self._apply_all(conn, pending, current)

    def _apply_all(self, conn: sqlite3.Connection,
                   pending: list, previous: int) -> None:
        """Run all pending migrations plus their version bumps in one txn.

        One transaction for the whole batch: SQLite DDL is transactional,
        so a failure anywhere rolls the database back to ``previous``
        exactly as before, but a fresh database pays a single commit
        (single fsync) instead of one per migration.
        """
        # BEGIN IMMEDIATE acquires the write lock up front so a second
        # process migrating the same database waits (up to the connect
        # timeout) instead of deadlocking on lock upgrade.
        conn.execute("BEGIN IMMEDIATE")
        failed = pending[0]
        try:
            for m in pending:
                failed = m
                conn.execute("PRAGMA user_version = %d" % m.version)
                m.func(conn)
            conn.execute("COMMIT")
        except BaseException as exc:
            with _suppress_transaction_error(conn):
                conn.execute("ROLLBACK")
            raise MigrationFailure(
                "schema %r: migration %d (%s) failed: %s — the database is "
                "intact at version %d (the failed migration was rolled back)."
                % (self.name, failed.version, failed.description, exc,
                   previous)
            ) from exc


class _suppress_transaction_error:
    """Context manager that swallows errors from ROLLBACK (e.g. no txn)."""

    def __init__(self, conn=None):
        self.conn = conn

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return exc_type is not None and issubclass(exc_type, sqlite3.Error)


class SchemaRegistry:
    """Maps schema names to :class:`Schema` objects."""

    def __init__(self):
        self._schemas = {}

    def register(self, schema: Schema) -> None:
        """Register a schema under its name; replaces any previous entry."""
        self._schemas[schema.name] = schema

    def get(self, name: str) -> Schema:
        """Return the schema registered under ``name``."""
        try:
            return self._schemas[name]
        except KeyError:
            raise KeyError(
                "no schema named %r registered (known: %s)"
                % (name, ", ".join(sorted(self._schemas)) or "none")
            ) from None

    def names(self):
        """Return the registered schema names, sorted."""
        return sorted(self._schemas)


#: The default registry. Stores register their schemas here so the
#: migration utility never needs to know anything about them.
registry = SchemaRegistry()


def register(schema: Schema) -> None:
    """Register a schema in the default registry."""
    registry.register(schema)


def get_schema(name: str) -> Schema:
    """Look up a schema by name in the default registry."""
    return registry.get(name)


# The schema-change helpers (and ``connect``) live in the helpers module;
# re-export them here so ``core.<helper>`` keeps working for importers
# that used the pre-split monolith (e.g. the schema modules, which call
# ``migrations.create_index`` through this module).
try:
    from .helpers import (  # noqa: E402  (circular-safe: helpers imports
        add_column,      # DEFAULT_TIMEOUT from core, which is defined
        connect,         # above this import).
        create_index,
        drop_column,
        rebuild_table,
        rename_column,
        rename_table,
    )
except ImportError:  # loaded as a bare top-level module (migrations/ on sys.path)
    from helpers import (  # noqa: F401
        add_column,
        connect,
        create_index,
        drop_column,
        rebuild_table,
        rename_column,
        rename_table,
    )

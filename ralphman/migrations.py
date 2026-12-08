#!/usr/bin/env python3
"""Stdlib-only SQLite migrations utility for RalphMan.

This module provides the core migration mechanism:

* :class:`Migration` — one versioned schema change (a version number, a
  description, and a callable receiving an open ``sqlite3.Connection``);
* :class:`Schema` — a named, ordered collection of migrations with
  ``current_version()`` / ``migrate()``;
* :func:`register` / :func:`get_schema` — a registry mapping schema names
  (e.g. ``"chats"``, ``"chat-messages"``) to :class:`Schema` objects, so
  each store can declare which schema it owns.

Design notes / correctness properties
-------------------------------------

* **Atomicity per migration**: each migration and its ``user_version``
  bump run inside a single transaction. SQLite DDL is transactional, so a
  failure mid-migration leaves the database exactly at the previous
  version. On failure a :class:`MigrationError` is raised naming the
  failing migration and stating the database is intact.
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
  branching. A bad migration is fixed by a new migration.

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

        Idempotent: on an already-current database this is a no-op. Each
        migration and its ``user_version`` bump run in a single
        ``BEGIN IMMEDIATE`` transaction; on failure the transaction is
        rolled back and a :class:`MigrationFailure` is raised naming the
        failing migration. The database is left intact at the previous
        version.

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
        for m in self.migrations:
            if m.version <= current:
                continue
            self._apply(conn, m, current)
            current = m.version

    def _apply(self, conn: sqlite3.Connection, m: Migration, previous: int) -> None:
        """Run one migration plus its version bump in one transaction."""
        # BEGIN IMMEDIATE acquires the write lock up front so a second
        # process migrating the same database waits (up to the connect
        # timeout) instead of deadlocking on lock upgrade.
        conn.execute("BEGIN IMMEDIATE")
        try:
            m.func(conn)
            conn.execute("PRAGMA user_version = %d" % m.version)
            conn.execute("COMMIT")
        except BaseException as exc:
            with _suppress_transaction_error(conn):
                conn.execute("ROLLBACK")
            raise MigrationFailure(
                "schema %r: migration %d (%s) failed: %s — the database is "
                "intact at version %d (the failed migration was rolled back)."
                % (self.name, m.version, m.description, exc, previous)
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


def connect(path: str, timeout: float = DEFAULT_TIMEOUT) -> sqlite3.Connection:
    """Open a SQLite database ready for migration.

    Returns a connection in autocommit mode (``isolation_level=None``) so
    :meth:`Schema.migrate` controls transactions explicitly, with the
    given busy timeout so a racing migrator waits for the write lock.
    """
    conn = sqlite3.connect(path, timeout=timeout, isolation_level=None)
    return conn
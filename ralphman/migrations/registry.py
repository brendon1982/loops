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
2. Write the schema change using the helper functions below rather than
   hand-rolled DDL where a helper exists.
3. Add a step-up test in ``tests/test_migrations.py`` (or the owning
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

Schema-change helpers
---------------------

The module also provides small helpers for the schema changes migrations
actually write, so individual migrations do not hand-roll SQLite's sharp
edges:

* :func:`add_column` — add a column with a default, backfilling existing
  rows;
* :func:`drop_column` — drop a column via table rebuild (works on all
  supported SQLite versions, including those older than 3.35);
* :func:`rename_table` / :func:`rename_column` — native ``ALTER TABLE ...
  RENAME`` where available, falling back to rebuild where not;
* :func:`create_index` — first-class index creation;
* :func:`rebuild_table` — the general table-rebuild primitive the
  destructive helpers are built on, exposed for migrations that need it
  directly.

Every helper takes an open connection and runs inside the migration's
transaction, so data backfills (e.g. ``add_column`` with a default) are
atomic with the DDL: a failure rolls the backfill back too. Caveat: a
backfill on a very large table holds the write lock for its duration;
large-table backfills should be batched (irrelevant at current scale,
but worth stating).

The rebuild path never relies on SQLite 3.35+ features (``DROP COLUMN``
/ ``RENAME COLUMN``), so the helpers work on the oldest SQLite bundled
with any supported Python.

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


#: Minimum SQLite version with native ``ALTER TABLE ... RENAME COLUMN``.
_RENAME_COLUMN_MIN = (3, 25, 0)


def _sqlite_version_tuple():
    """Return ``sqlite3.sqlite_version`` as a comparable tuple."""
    return tuple(int(p) for p in sqlite3.sqlite_version.split(".")[:3])


def _quote(name: str) -> str:
    """Quote an identifier for SQLite (double quotes, escaped)."""
    return '"%s"' % name.replace('"', '""')


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table,),
    ).fetchone()
    return row is not None


def _column_names(conn: sqlite3.Connection, table: str):
    """Return the column names of ``table`` in order."""
    return [r[1] for r in conn.execute("PRAGMA table_info(%s)" % _quote(table))]


def _column_def(row) -> str:
    """Rebuild a column definition from a ``PRAGMA table_info`` row.

    Sufficient for the tables RalphMan creates (plain types, NOT NULL,
    defaults, single-column primary keys). Composite primary keys lose
    their key ordering; rebuild-based migrations on such tables should
    use :func:`rebuild_table` with explicit DDL instead.
    """
    _cid, name, ctype, notnull, dflt, pk = row
    parts = [_quote(name)]
    if ctype:
        parts.append(ctype)
    if notnull:
        parts.append("NOT NULL")
    if dflt is not None:
        parts.append("DEFAULT %s" % dflt)
    if pk:
        parts.append("PRIMARY KEY")
    return " ".join(parts)


def _rebuild_name(table: str) -> str:
    """The conventional temporary name used by the rebuild helpers."""
    return "_rebuild_%s" % table


def rebuild_table(conn: sqlite3.Connection, table: str, new_ddl: str,
                  copy_sql: str) -> None:
    """Rebuild ``table``: create a new table, copy data, drop, rename.

    Args:
        conn: open connection (inside the migration's transaction).
        table: the table being replaced.
        new_ddl: a ``CREATE TABLE`` statement for the replacement table.
            By convention the new table is named ``_rebuild_<table>``;
            this function drops any leftover table of that name first and
            renames it to ``table`` at the end.
        copy_sql: an ``INSERT INTO ... SELECT ...`` statement copying
            data from the old table into the new one.

    The whole sequence runs inside the caller's transaction: a failure
    anywhere rolls everything back. The primary key of the new table is
    whatever ``new_ddl`` declares — this function does not touch it.
    """
    if not _table_exists(conn, table):
        raise ValueError("rebuild_table: no such table %r" % table)
    new_table = _rebuild_name(table)
    conn.execute("DROP TABLE IF EXISTS %s" % _quote(new_table))
    conn.execute(new_ddl)
    conn.execute(copy_sql)
    conn.execute("DROP TABLE %s" % _quote(table))
    conn.execute("ALTER TABLE %s RENAME TO %s"
                 % (_quote(new_table), _quote(table)))


def add_column(conn: sqlite3.Connection, table: str, column: str,
               definition: str) -> None:
    """Add a column, backfilling existing rows when ``definition`` has a default.

    ``definition`` is everything after the column name, e.g.
    ``"TEXT NOT NULL DEFAULT 'pending'"``. With a ``DEFAULT``, SQLite
    backfills existing rows with that value automatically. Runs inside
    the migration's transaction.
    """
    conn.execute("ALTER TABLE %s ADD COLUMN %s %s"
                 % (_quote(table), _quote(column), definition))


def drop_column(conn: sqlite3.Connection, table: str, column: str) -> None:
    """Drop a column via table rebuild.

    ``ALTER TABLE ... DROP COLUMN`` only exists in SQLite 3.35+; the
    rebuild path (create new table without the column, copy data, drop
    old, rename) works on all supported SQLite versions. Column
    definitions are reconstructed from ``PRAGMA table_info``; for
    anything fancier (composite primary keys, triggers, views
    referencing the column) use :func:`rebuild_table` directly.
    """
    if not _table_exists(conn, table):
        raise ValueError("drop_column: no such table %r" % table)
    rows = conn.execute("PRAGMA table_info(%s)" % _quote(table)).fetchall()
    kept = [r for r in rows if r[1] != column]
    if len(kept) == len(rows):
        raise ValueError("drop_column: table %r has no column %r" % (table, column))
    if not kept:
        raise ValueError("drop_column: cannot drop the only column of %r" % table)
    new_table = _rebuild_name(table)
    cols_sql = ", ".join(_column_def(r) for r in kept)
    new_ddl = "CREATE TABLE %s (%s)" % (_quote(new_table), cols_sql)
    col_list = ", ".join(_quote(r[1]) for r in kept)
    copy_sql = "INSERT INTO %s (%s) SELECT %s FROM %s" % (
        _quote(new_table), col_list, col_list, _quote(table))
    rebuild_table(conn, table, new_ddl, copy_sql)


def rename_table(conn: sqlite3.Connection, old: str, new: str) -> None:
    """Rename a table using native ``ALTER TABLE ... RENAME TO``.

    ``RENAME TO`` has existed since long before any supported SQLite
    version, so there is no rebuild fallback. Indexes and references
    follow the table automatically.
    """
    if not _table_exists(conn, old):
        raise ValueError("rename_table: no such table %r" % old)
    conn.execute("ALTER TABLE %s RENAME TO %s" % (_quote(old), _quote(new)))


def rename_column(conn: sqlite3.Connection, table: str, old: str,
                  new: str) -> None:
    """Rename a column, using native ``RENAME COLUMN`` where available.

    Native ``ALTER TABLE ... RENAME COLUMN`` requires SQLite 3.25+;
    older versions fall back to a table rebuild. Either way the column
    keeps its type, default, and primary-key status.
    """
    if not _table_exists(conn, table):
        raise ValueError("rename_column: no such table %r" % table)
    if old not in _column_names(conn, table):
        raise ValueError("rename_column: table %r has no column %r" % (table, old))
    if _sqlite_version_tuple() >= _RENAME_COLUMN_MIN:
        conn.execute("ALTER TABLE %s RENAME COLUMN %s TO %s"
                     % (_quote(table), _quote(old), _quote(new)))
        return
    # Fallback: rebuild the table with the column renamed.
    rows = conn.execute("PRAGMA table_info(%s)" % _quote(table)).fetchall()
    new_table = _rebuild_name(table)
    defs = []
    for r in rows:
        if r[1] == old:
            r = (r[0], new) + tuple(r[2:])
        defs.append(_column_def(r))
    new_ddl = "CREATE TABLE %s (%s)" % (_quote(new_table), ", ".join(defs))
    select_cols = ", ".join(
        "%s AS %s" % (_quote(r[1]), _quote(new)) if r[1] == old
        else _quote(r[1])
        for r in rows)
    copy_sql = "INSERT INTO %s SELECT %s FROM %s" % (
        _quote(new_table), select_cols, _quote(table))
    rebuild_table(conn, table, new_ddl, copy_sql)


def create_index(conn: sqlite3.Connection, name: str, table: str,
                 columns, unique: bool = False) -> None:
    """Create an index on ``table`` over ``columns`` (a string or list).

    ``columns`` may be a single column name or a sequence of names;
    the index covers them in order. ``unique=True`` creates a UNIQUE
    index.
    """
    if isinstance(columns, str):
        columns = [columns]
    cols = list(columns)
    if not cols:
        raise ValueError("create_index: at least one column is required")
    col_list = ", ".join(_quote(c) for c in cols)
    conn.execute("CREATE %sINDEX %s ON %s (%s)"
                 % ("UNIQUE " if unique else "", _quote(name),
                    _quote(table), col_list))


def connect(path: str, timeout: float = DEFAULT_TIMEOUT,
            journal_mode: str = None) -> sqlite3.Connection:
    """Open a SQLite database ready for migration.

    Returns a connection in autocommit mode (``isolation_level=None``) so
    :meth:`Schema.migrate` controls transactions explicitly, with the
    given busy timeout so a racing migrator waits for the write lock.

    The connection is switched to WAL + ``synchronous=NORMAL`` (best
    effort — see below), matching every other writer in the workspace.
    ``journal_mode`` is a durable property of the database file, and the
    production readers/writers of these databases already open them via
    ``tools.sqlite_conn`` (WAL), so this only moves the switch earlier.

    ``journal_mode`` (default ``None``) is a test-only seam mirroring
    :func:`tools.sqlite_conn.connect`: ``None`` keeps the production
    behaviour (best-effort WAL); an explicit value (e.g. ``"OFF"``)
    replaces the WAL pragma so throwaway test databases skip the WAL
    close-time checkpoint. Production call sites never pass it.

    Deliberately NOT routed through ``tools.sqlite_conn``: migration
    connections need autocommit (``isolation_level=None``), their own
    timeout semantics, and transaction control owned by
    :meth:`Schema.migrate` — none of which the shared factory offers.
    """
    conn = sqlite3.connect(path, timeout=timeout, isolation_level=None)
    # Best effort: ``PRAGMA journal_mode=WAL`` needs an exclusive lock and
    # fails with "database is locked" if another connection holds the
    # file. That is not fatal — the file keeps its current journal mode
    # and the migration proceeds; the pragmas are simply skipped.
    try:
        conn.execute("PRAGMA journal_mode=%s" % (journal_mode or "WAL"))
        conn.execute("PRAGMA synchronous=NORMAL")
    except sqlite3.OperationalError:
        pass
    return conn
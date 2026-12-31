#!/usr/bin/env python3
"""The workspace registry store: CRUD over the control plane's registry.

One SQLite database (the registry file under the control plane's data
dir — never inside any workspace's data location) holding one row per
registry entry. All access goes through this store so every database
is brought up to date by the migrations machinery before any read or
write (``ralphman/migrations/registry_migrations.py`` registers the
schema); raw connections in feature code are forbidden.

Validation rules (raised as :class:`RegistryError` subclasses, mapped
to HTTP 400/409 by the route layer):

* ``name`` must be a non-empty string, unique across entries;
* ``workspace_directory`` must be an existing absolute path;
* ``data_dir`` must be an absolute path and must not collide with
  another entry's (a workspace's data location is strictly distinct
  from every other entry's);
* ``worktree_root`` is optional; empty means the worktree feature is
  disabled for this workspace. When set it must be an absolute path;
* ``dist_dir`` is optional (the directory whose ``server.py`` launches
  the instance — under the src layout that is the artifact's
  ``src/ralphman/`` directory); empty means the control plane's own
  checkout runs it. When set it must be an absolute path;
* ``launch_command`` is optional (the argv the instance is launched
  with, as space-separated tokens); empty means the derived command is
  used (see :func:`ralphman.registry.launch.default_launch_command`).
  When set it must be a non-blank string;
* ``port`` must be an integer in the valid TCP range.

At create time ``data_dir`` and ``port`` may be omitted (``None``):
the store resolves them through :mod:`ralphman.registry.defaults`
(the OS application-data dir under ``RalphMan/workspaces/<slug>``,
and the smallest port at or above the scan base that is both free in
the registry and passes a best-effort OS availability probe) BEFORE
validation, so the resolved values pass the normal checks above and
are stored like any explicit value. Because the resolution scan and
the insert are not one atomic transaction, a default-resolved value
that loses a uniqueness race against a concurrent writer triggers a
bounded re-resolve-and-retry (see ``create_entry``). Explicit values
never retry — a caller-supplied collision stays the normal 400/409.
Updates are untouched.

Timestamps come from the clock seam (``clock.now()``); tests inject a
``FakeClock`` instead of asserting on real wall-clock values.
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import uuid

try:
    from shared.clock import Clock, RealClock
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from shared.clock import Clock, RealClock

try:
    from ralphman.migrations import registry_migrations
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import migrations
    registry_migrations = migrations.registry_migrations

try:
    from ralphman.registry import defaults as _defaults
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import defaults as _defaults

try:
    from tools import sqlite_conn
except ImportError:  # running with ralphman/ itself on sys.path (server)
    # The workspace root is not on sys.path in server mode; add it so
    # ``tools`` (which must stay importable without ralphman/) resolves.
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from tools import sqlite_conn

#: The default registry database file name inside the data dir.
DEFAULT_DB_FILENAME = "registry.db"

#: Valid TCP port range.
MIN_PORT = 1
MAX_PORT = 65535

logger = logging.getLogger(__name__)

#: Registry entry ids are uuid4 hex (like card ids); anything else on a
#: lookup path is treated as "not found".
_ID_RE = re.compile(r"^[0-9a-f]{32}$")

#: Attempts for a create whose default-resolved field lost a race
#: against a concurrent writer (see ``create_entry``).
_CREATE_MAX_ATTEMPTS = 3

#: The launch-command template is split into argv with shlex (POSIX
#: rules), so quote characters would be re-interpreted as shell-style
#: quoting and change the tokenisation; reject them at validation time
#: so the stored template and the spawned argv cannot diverge.
_QUOTE_RE = re.compile(r'["\']')

_COLUMNS = ("id", "name", "workspace_directory", "data_dir",
            "worktree_root", "dist_dir", "launch_command", "port",
            "created", "updated")


class RegistryError(ValueError):
    """A registry entry failed validation (mapped to HTTP 400)."""


class DuplicateEntryError(RegistryError):
    """The entry collides with another entry (name or data dir).

    Subclassed separately so the route layer can answer 409 instead of
    the plain 400 the other validation failures map to.
    """


class WorkspaceNotFoundError(Exception):
    """Raised when a registry entry id does not exist."""


def _row_to_dict(row: sqlite3.Row) -> dict:
    return {name: row[name] for name in _COLUMNS}


def _validate_id(workspace_id: str) -> str:
    """Validate an entry id; raises WorkspaceNotFoundError if malformed."""
    workspace_id = (workspace_id or "").strip()
    if not _ID_RE.match(workspace_id):
        raise WorkspaceNotFoundError("Workspace not found: %s" % workspace_id)
    return workspace_id


class RegistryStore:
    """CRUD store over the control plane's workspace registry.

    ``path`` is the registry database file; the parent directory is
    created on first write. ``journal_mode`` is the test-only seam
    every other store in this codebase carries (see
    ``tools/support/sqlite_conn.py``); production never passes it. ``clock``
    is the injectable timestamp source (the clock seam).
    """

    def __init__(self, path: str, journal_mode: str = None, clock=None):
        self.path = path
        self.journal_mode = journal_mode
        self._clock = clock if clock is not None else RealClock()
        self._migrate()

    # -- connection / migration ------------------------------------------

    def _migrate(self) -> None:
        """Bring the registry database up to date via migrations."""
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        from ralphman import migrations as _migrations
        conn = _migrations.connect(self.path, journal_mode=self.journal_mode)
        try:
            registry_migrations.WORKSPACE_REGISTRY_SCHEMA.migrate(conn)
        finally:
            conn.close()

    def _db(self):
        """Context manager yielding a registry connection, always closed.

        Delegates to :func:`tools.sqlite_conn.connection` — the shared
        factory (WAL + synchronous=NORMAL, commit on success, rollback
        on exception, always close). Migrations ran at construction, so
        a connection from here always sees the current schema.
        """
        return sqlite_conn.connection(self.path, journal_mode=self.journal_mode)

    # -- reads -------------------------------------------------------------

    def list_entries(self) -> list:
        """Return every registry entry, ordered by name."""
        with self._db() as conn:
            rows = conn.execute(
                "SELECT * FROM workspaces ORDER BY name COLLATE NOCASE"
            ).fetchall()
        return [_row_to_dict(row) for row in rows]

    def get_entry(self, workspace_id: str) -> dict:
        """Return one registry entry by id.

        Raises:
            WorkspaceNotFoundError: if the id does not exist.
        """
        workspace_id = _validate_id(workspace_id)
        with self._db() as conn:
            row = conn.execute(
                "SELECT * FROM workspaces WHERE id = ?",
                (workspace_id,)).fetchone()
        if row is None:
            raise WorkspaceNotFoundError(
                "Workspace not found: %s" % workspace_id)
        return _row_to_dict(row)

    # -- writes -------------------------------------------------------------

    def create_entry(self, name, workspace_directory, data_dir,
                     worktree_root=None, dist_dir=None,
                     launch_command=None, port=None) -> dict:
        """Validate and insert one registry entry; returns the record.

        Default resolution (``data_dir`` / ``port`` omitted) is not one
        atomic step with the insert: a concurrent writer can commit a
        row between the resolution scan and the INSERT. When a
        DEFAULT-resolved value therefore violates a unique index, the
        defaults are re-resolved against the fresh registry state and
        the insert retried, up to :data:`_CREATE_MAX_ATTEMPTS` total
        attempts; exhausting them re-raises the last error. Explicit
        values are never retried — a caller-supplied collision is a
        user-facing 400/409, not a race.

        Raises:
            RegistryError: on any validation failure (see module
                docstring), including name/data_dir collisions
                (:class:`DuplicateEntryError`).
        """
        # Only default-resolved fields participate in the race retry:
        # a caller-supplied collision stays the existing 400/409 error.
        # The per-attempt None-ness of each field drives re-resolution:
        # after a raced attempt resets them below, the next attempt
        # resolves against the fresh registry state instead of
        # re-inserting values known to be stale.
        omitted_data_dir = data_dir is None
        omitted_port = port is None
        retryable = omitted_data_dir or omitted_port
        for attempt in range(1, _CREATE_MAX_ATTEMPTS + 1):
            if omitted_data_dir or omitted_port:
                data_dir, port = self._resolve_defaults(
                    workspace_directory, data_dir, port)
            try:
                return self._insert_entry(
                    name, workspace_directory, data_dir, worktree_root,
                    dist_dir, launch_command, port)
            except (sqlite3.IntegrityError,
                    DuplicateEntryError) as exc:
                # A race on a default-resolved field can surface as
                # either error: the pre-write uniqueness check catching
                # the competitor's committed row, or the unique-index
                # backstop at the INSERT itself. Both are retryable
                # while a default-resolved value could still change;
                # an explicit value's collision is never retried.
                if not retryable or attempt == _CREATE_MAX_ATTEMPTS:
                    if isinstance(exc, sqlite3.IntegrityError):
                        raise DuplicateEntryError(
                            "A workspace with that name or data dir "
                            "already exists.") from exc
                    raise
                if omitted_data_dir:
                    data_dir = None
                if omitted_port:
                    port = None
                logger.debug(
                    "create raced on defaults (attempt %d of %d); "
                    "re-resolving", attempt, _CREATE_MAX_ATTEMPTS,
                    exc_info=True, extra={"workspace_name": name})
        # Unreachable: the final attempt always raises. Defensive so a
        # future loop rewrite cannot fall off the end returning None.
        raise DuplicateEntryError(
            "A workspace with that name or data dir already exists.")

    def _insert_entry(self, name, workspace_directory, data_dir,
                      worktree_root, dist_dir, launch_command, port) -> dict:
        """Validate one create's fields and insert it; returns the record.

        Raises whatever ``_validate`` and the insert raise, verbatim
        (``RegistryError`` / ``sqlite3.IntegrityError``) — translating
        the insert's uniqueness violation is :meth:`create_entry`'s job,
        because it owns the race-retry policy.
        """
        values = self._validate(name, workspace_directory, data_dir,
                                worktree_root, dist_dir, launch_command,
                                port, exclude_id=None)
        entry_id = uuid.uuid4().hex
        now = self._clock.now()
        with self._db() as conn:
            conn.execute(
                "INSERT INTO workspaces (id, name, workspace_directory, "
                "data_dir, worktree_root, dist_dir, launch_command, "
                "port, created, updated) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (entry_id, values["name"], values["workspace_directory"],
                 values["data_dir"], values["worktree_root"],
                 values["dist_dir"], values["launch_command"],
                 values["port"], now, now))
        return self.get_entry(entry_id)

    def update_entry(self, workspace_id: str, name=None,
                     workspace_directory=None, data_dir=None,
                     worktree_root=None, dist_dir=None,
                     launch_command=None, port=None) -> dict:
        """Apply the supplied fields to one entry; returns the record.

        ``None`` means "leave this field unchanged" for every field.
        ``worktree_root=""`` (empty string) explicitly disables the
        worktree feature; ``dist_dir=""`` and ``launch_command=""``
        explicitly return the entry to the derived defaults — all three
        are values, not "unchanged".

        Raises:
            WorkspaceNotFoundError: if the id does not exist.
            RegistryError / DuplicateEntryError: on validation failure.
        """
        workspace_id = _validate_id(workspace_id)
        existing = self.get_entry(workspace_id)
        merged = {
            "name": existing["name"] if name is None else name,
            "workspace_directory": (existing["workspace_directory"]
                                    if workspace_directory is None
                                    else workspace_directory),
            "data_dir": existing["data_dir"] if data_dir is None else data_dir,
            "worktree_root": (existing["worktree_root"] if worktree_root
                              is None else worktree_root),
            "dist_dir": existing["dist_dir"] if dist_dir is None else dist_dir,
            "launch_command": (existing["launch_command"] if launch_command
                               is None else launch_command),
            "port": existing["port"] if port is None else port,
        }
        values = self._validate(merged["name"], merged["workspace_directory"],
                                merged["data_dir"], merged["worktree_root"],
                                merged["dist_dir"], merged["launch_command"],
                                merged["port"], exclude_id=workspace_id)
        with self._db() as conn:
            conn.execute(
                "UPDATE workspaces SET name = ?, workspace_directory = ?, "
                "data_dir = ?, worktree_root = ?, dist_dir = ?, "
                "launch_command = ?, port = ?, updated = ? WHERE id = ?",
                (values["name"], values["workspace_directory"],
                 values["data_dir"], values["worktree_root"],
                 values["dist_dir"], values["launch_command"],
                 values["port"], self._clock.now(), workspace_id))
        return self.get_entry(workspace_id)

    def delete_entry(self, workspace_id: str) -> None:
        """Remove one registry entry by id.

        The workspace's data location is NOT touched — deleting the
        registry entry forgets the workspace; it never deletes the
        workspace's board/chat/goal data.

        The running-instance refusal lives in the route layer above
        (``registry.routes.handle_registry_delete``): the store must
        stay free of supervision concerns, and the refusal is a
        request-level 409, not a validation error. This method only
        deletes.

        Raises:
            WorkspaceNotFoundError: if the id does not exist.
        """
        workspace_id = _validate_id(workspace_id)
        with self._db() as conn:
            cursor = conn.execute(
                "DELETE FROM workspaces WHERE id = ?", (workspace_id,))
            if cursor.rowcount == 0:
                raise WorkspaceNotFoundError(
                    "Workspace not found: %s" % workspace_id)

    # -- create-time default resolution -------------------------------------

    def _resolve_defaults(self, workspace_directory, data_dir, port):
        """Resolve an omitted data_dir and/or port; returns (data_dir, port).

        Resolution happens only when the caller omitted the value
        (``None``); explicit values flow through untouched. The data
        dir comes from the OS application-data convention with a
        collision-checked slug; the port from the smallest scan port
        that is free in the registry AND passes a best-effort OS
        availability probe (see :mod:`ralphman.registry.defaults`).
        """
        if data_dir is None:
            existing = [row["data_dir"]
                        for row in self._all_rows("SELECT data_dir FROM "
                                                  "workspaces")]
            data_dir = _defaults.default_data_dir(workspace_directory,
                                                  existing)
        if port is None:
            existing_ports = [row["port"]
                              for row in self._all_rows("SELECT port FROM "
                                                        "workspaces")]
            port = _defaults.default_port(existing_ports)
        return data_dir, port

    def _all_rows(self, query: str) -> list:
        """Run one read query against the registry; returns every row."""
        with self._db() as conn:
            return conn.execute(query).fetchall()

    # -- validation ---------------------------------------------------------

    def _validate(self, name, workspace_directory, data_dir, worktree_root,
                  dist_dir, launch_command, port, exclude_id=None) -> dict:
        """Validate one entry's fields; returns the normalised values.

        ``exclude_id`` lets the uniqueness checks ignore one entry (the
        entry being updated, so keeping its own name/data dir is fine).
        """
        if not isinstance(name, str) or not name.strip():
            raise RegistryError("name must be a non-empty string.")
        name = name.strip()
        workspace_directory = self._validate_path(
            workspace_directory, "workspace_directory")
        data_dir = self._validate_path(data_dir, "data_dir")
        if worktree_root is not None:
            if not isinstance(worktree_root, str):
                raise RegistryError("worktree_root must be a string.")
            if worktree_root.strip():
                worktree_root = self._validate_path(
                    worktree_root, "worktree_root")
            else:
                worktree_root = ""
        else:
            worktree_root = ""
        if dist_dir is not None:
            if not isinstance(dist_dir, str):
                raise RegistryError("dist_dir must be a string.")
            if dist_dir.strip():
                dist_dir = self._validate_path(dist_dir, "dist_dir")
            else:
                dist_dir = ""
        else:
            dist_dir = ""
        if launch_command is None:
            launch_command = ""
        elif not isinstance(launch_command, str):
            raise RegistryError("launch_command must be a string.")
        launch_command = launch_command.strip()
        if not launch_command:
            launch_command = ""
        elif _QUOTE_RE.search(launch_command):
            raise RegistryError(
                "launch_command must not contain double-quote characters.")
        if not isinstance(port, int) or isinstance(port, bool):
            raise RegistryError("port must be an integer.")
        if not (MIN_PORT <= port <= MAX_PORT):
            raise RegistryError(
                "port must be between %d and %d." % (MIN_PORT, MAX_PORT))
        self._check_unique(name, data_dir, exclude_id=exclude_id)
        return {
            "name": name,
            "workspace_directory": workspace_directory,
            "data_dir": data_dir,
            "worktree_root": worktree_root,
            "dist_dir": dist_dir,
            "launch_command": launch_command,
            "port": port,
        }

    @staticmethod
    def _validate_path(value, field: str) -> str:
        """Validate an absolute-path field; returns the normalised path.

        ``os.path.abspath`` would silently accept relative paths, so
        ``os.path.isabs`` is checked first — the registry stores the
        path exactly as validated, and a relative path here would make
        every consumer's resolution ambiguous.
        """
        if not isinstance(value, str) or not value.strip():
            raise RegistryError("%s must be a non-empty string." % field)
        value = value.strip()
        if not os.path.isabs(value):
            raise RegistryError(
                "%s must be an absolute path, got: %s" % (field, value))
        return os.path.normpath(value)

    def _check_unique(self, name, data_dir, exclude_id=None) -> None:
        """Reject a name or data_dir already used by another entry."""
        with self._db() as conn:
            rows = conn.execute(
                "SELECT id, name, data_dir FROM workspaces").fetchall()
        for row in rows:
            if exclude_id is not None and row["id"] == exclude_id:
                continue
            if row["name"].lower() == name.lower():
                raise DuplicateEntryError(
                    "A workspace named %r already exists." % name)
            # Same data location under another entry: a workspace's data
            # dir has exactly one owner (one writer per data dir).
            if os.path.normcase(row["data_dir"]) == os.path.normcase(data_dir):
                raise DuplicateEntryError(
                    "Another workspace already uses the data dir: %s"
                    % data_dir)

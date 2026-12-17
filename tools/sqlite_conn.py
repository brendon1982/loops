"""The one place SQLite connection settings live.

Every production ``sqlite3.connect`` call site in this workspace goes
through :func:`connect` (or its context-manager wrapper :func:`connection`),
so the connection settings — WAL mode, synchronous level, busy timeout,
row factory, read-only URIs — are configured in one place instead of
being repeated (and forgotten) at every call site.

Modes
-----

``mode="writer"``
    Sets ``PRAGMA journal_mode=WAL`` and ``PRAGMA synchronous=NORMAL``.
    WAL is a durable property of the database file set by a writer: once
    a writer switches the file to WAL, every later connection (reader or
    writer) inherits it. The pragmas must be set before any ``BEGIN``,
    because the safety level cannot change inside a transaction.

    The journal-mode pragma is best-effort: a journal-mode *change*
    needs an exclusive lock and can fail with ``SQLITE_BUSY``
    immediately (it does not wait out the busy timeout the way ordinary
    statements do) when another connection holds the lock because it is
    writing — which almost always means the file is already WAL, so the
    pragma would be a no-op anyway. On failure the connection simply
    proceeds. Worst case (a legacy rollback-journal DB whose first
    writer hits a lock during the pragma): that connection continues in
    the old mode — writes still work, just with the slower per-commit
    fsync cost — and the next uncontended connection flips the file to
    WAL. A transient perf blip, never a correctness issue. The
    migration registry (``ralphman/migrations/helpers.py``) already
    treats this pragma as best-effort, so the "WAL enforced on every
    connection" guarantee was never actually held; this makes the two
    connection paths consistent. ``PRAGMA synchronous=NORMAL`` is NOT
    guarded: it is a per-connection setting that takes no locks and
    cannot fail with ``SQLITE_BUSY``.

``mode="reader"``
    No pragmas (the file's journal mode is inherited); only the busy
    timeout is configured.

``mode="readonly"``
    Builds the ``file:...?mode=ro`` URI itself (with correct Windows
    path escaping) and opens with ``uri=True``. No pragmas, no writes
    possible — a write attempt fails at the connection level.

The only deliberate exclusion is ``ralphman/migrations/helpers.py``'s
``connect()``: migration connections need autocommit
(``isolation_level=None``) and their own timeout semantics, with
transaction control owned by ``Schema.migrate``.

Test-only seam: ``journal_mode``
--------------------------------

``connect()``/``connection()`` accept an optional ``journal_mode``
keyword (default ``None``). ``None`` — the production default — keeps
the behaviour above exactly: writer mode sets WAL +
synchronous=NORMAL. Passing an explicit mode (e.g. ``"OFF"``) makes a
*writer* connection set that journal mode instead of WAL, for
disposable test databases where the WAL close-time checkpoint (and the
``-wal``/``-shm`` file churn) is pure overhead. Production call sites
never pass the keyword, so production behaviour is unchanged; the
reader/readonly modes ignore it (they set no journal-mode pragma).

Import surface
--------------

Stdlib only, and importable with just the workspace root on
``sys.path`` (no ``ralphman`` imports), because both the server and the
loops import ``tools/``.
"""

from __future__ import annotations

import contextlib
import sqlite3

#: The modes :func:`connect` accepts.
MODES = ("writer", "reader", "readonly")


def _readonly_uri(path: str) -> str:
    """Build a ``file:...?mode=ro`` URI for ``path``.

    Windows paths use backslashes and may contain characters that are
    special in URIs (``?``, ``#``, ``%``); ``pathlib``'s ``as_uri``
    handles the escaping correctly on every platform. The URI form
    without ``SQLITE_OPEN_CREATE`` also guarantees a missing file is an
    error rather than a newly created database.
    """
    import pathlib
    return pathlib.Path(path).as_uri() + "?mode=ro"


def connect(path: str, mode: str = "writer", timeout: float = 30,
            row_factory: bool = True, journal_mode: str = None,
            **kwargs) -> sqlite3.Connection:
    """Open ``path`` as a configured ``sqlite3.Connection``.

    ``mode`` selects the connection kind (see the module docstring):
    ``"writer"`` (default), ``"reader"``, or ``"readonly"``. ``timeout``
    is the busy timeout in seconds. ``row_factory`` (default True) sets
    ``sqlite3.Row`` so rows can be accessed by column name.

    ``journal_mode`` (default ``None``) is a test-only seam: ``None``
    keeps the production behaviour (writer mode sets WAL);
    an explicit value (e.g. ``"OFF"``) replaces the WAL pragma for
    writer connections so throwaway test databases skip the WAL
    close-time checkpoint. It is ignored by reader/readonly modes.

    ``kwargs`` are passed straight to ``sqlite3.connect`` for the few
    call sites that genuinely need them (e.g. ``check_same_thread`` for
    the long-lived chats catalogue connections).
    """
    if mode not in MODES:
        raise ValueError("Invalid mode: %r (allowed: %s)"
                         % (mode, ", ".join(MODES)))
    if mode == "readonly":
        # nosemgrep: no-raw-sqlite-connect -- this module is the sanctioned
        # connection seam; production call sites route through here, and
        # the store layers migrations on top.
        conn = sqlite3.connect(_readonly_uri(path), uri=True,  # nosemgrep: no-raw-sqlite-connect
                               timeout=timeout, **kwargs)
    else:
        # nosemgrep: no-raw-sqlite-connect -- sanctioned connection seam
        # (see module docstring).
        conn = sqlite3.connect(path, timeout=timeout,  # nosemgrep: no-raw-sqlite-connect
                               **kwargs)
    if row_factory:
        conn.row_factory = sqlite3.Row
    if mode == "writer":
        # WAL + synchronous=NORMAL: a commit in the default journal mode
        # costs ~8ms (fsync per commit) on this platform; in WAL/NORMAL
        # it costs ~0.03ms. WAL is a durable property of the database
        # file set by a writer; readers inherit it. The pragmas must be
        # set before any BEGIN, since the safety level cannot change
        # inside a transaction. Durability is unchanged across process
        # crashes; only a power loss can lose the last transactions
        # (the standard WAL tradeoff).
        # ``journal_mode`` is the test-only override (see module
        # docstring); production never passes it, so the default path
        # below is byte-for-byte the previous behaviour.
        # Best effort: a journal-mode change needs an exclusive lock
        # and can fail with SQLITE_BUSY immediately when another
        # connection holds the lock because it is writing — which
        # almost always means the file is already WAL, so the pragma
        # would be a no-op anyway. On failure the connection proceeds
        # in whatever mode the file already has (see the module
        # docstring for the full reasoning; the migration registry
        # treats this pragma the same way).
        try:
            conn.execute("PRAGMA journal_mode=%s"
                         % (journal_mode or "WAL"))
        except sqlite3.OperationalError:
            pass
        conn.execute("PRAGMA synchronous=NORMAL")
    return conn


@contextlib.contextmanager
def connection(path: str, mode: str = "writer", timeout: float = 30,
               row_factory: bool = True, journal_mode: str = None,
               **kwargs):
    """Context manager yielding a connection with the established discipline.

    ``with conn:`` on a sqlite3 connection only commits/rolls back a
    transaction; it does NOT close the connection. Every access must
    therefore close the connection explicitly, otherwise the handle
    stays open until garbage collection and triggers
    ``ResourceWarning: unclosed database``. This manager commits on
    success, rolls back on exception, and always closes.
    """
    conn = connect(path, mode=mode, timeout=timeout,
                   row_factory=row_factory, journal_mode=journal_mode,
                   **kwargs)
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()

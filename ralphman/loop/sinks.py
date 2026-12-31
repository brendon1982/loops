"""Event sinks for the v2 loop engine.

The engine never writes to the filesystem for logging; every event goes
through an :class:`EventSink`. Two implementations ship here:

* :class:`SqliteEventSink` — writes rows into the goal database's
  ``events`` table (schema from ``ralphman/board_migrations``)
  and tracks iteration rows in ``iterations``;
* :class:`MemorySink` — an in-memory list sink for tests.

Thread safety: the loop runs in its own thread while the server may read
the same database, so the SQLite sink opens a connection per write and
the memory sink guards its list with a lock.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import sys
import threading
import time
from typing import Protocol, runtime_checkable

logger = logging.getLogger(__name__)

try:
    from ralphman import migrations as _migrations
    from ralphman.migrations import board_migrations
except ImportError:  # running with ralphman/ itself on sys.path
    # ``board_migrations`` lives in the migrations package, not directly
    # on sys.path, so import the package (which aliases the schema
    # modules under their bare names) and pull the module out of it.
    import migrations
    board_migrations = migrations.board_migrations
    _migrations = migrations

try:
    from tools import sqlite_conn
except ImportError:  # running with ralphman/ itself on sys.path (server)
    # The workspace directory root is not on sys.path in server mode; add it so
    # ``tools`` (which must stay importable without ralphman/) resolves.
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from tools import sqlite_conn


@runtime_checkable
class EventSink(Protocol):
    """Where the loop engine sends its events.

    Implementations must be safe to call from the loop thread. ``payload``
    is a JSON-serialisable dict; ``created`` is a ``time.time()`` stamp
    chosen by the engine so all events of one run share a clock.
    ``run_id`` is the unique identity of one engine run: every callback
    carries it so rows from distinct runs of the same goal never
    collide.
    """

    def emit(self, run_id: str, iteration: int, kind: str,
             step: int | None, payload: dict, created: float) -> None:
        """Record one event from run ``run_id``."""
        ...

    def iteration_start(self, run_id: str, number: int,
                        created: float) -> None:
        """Record that iteration ``number`` has begun in run ``run_id``."""
        ...

    def iteration_finish(self, run_id: str, number: int, status: str,
                         created: float,
                         steps: int | None = None,
                         tokens: int | None = None) -> None:
        """Record the final status of iteration ``number`` in run
        ``run_id``.

        ``tokens`` is the iteration's summed ``completion_tokens``
        across its model calls (completion-only; prompt tokens are the
        running context and are never summed), or
        ``None`` when no call reported usage.
        """
        ...


class MemorySink:
    """In-memory event sink for tests.

    ``events`` is a list of dicts with keys ``run_id``, ``iteration``,
    ``kind``, ``step``, ``payload``, ``created``; ``iterations`` is a
    list of dicts with keys ``run_id``, ``number``, ``status``,
    ``started``, ``finished``, ``steps``, ``tokens``. Iteration rows are
    keyed by ``(run_id, number)`` — the same keying the SQLite sink
    uses — so rows from distinct runs never overwrite each other.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.events: list[dict] = []
        self.iterations: list[dict] = []

    def emit(self, run_id: str, iteration: int, kind: str,
             step: int | None, payload: dict, created: float) -> None:
        with self._lock:
            self.events.append({
                "run_id": run_id,
                "iteration": iteration,
                "kind": kind,
                "step": step,
                "payload": payload,
                "created": created,
            })

    def iteration_start(self, run_id: str, number: int,
                        created: float) -> None:
        with self._lock:
            self.iterations.append({
                "run_id": run_id,
                "number": number,
                "status": None,
                "started": created,
                "finished": None,
                "steps": None,
                "tokens": None,
            })

    def iteration_finish(self, run_id: str, number: int, status: str,
                         created: float,
                         steps: int | None = None,
                         tokens: int | None = None) -> None:
        """Record the iteration's finish; ``tokens`` is the summed
        completion tokens across the iteration's calls, or
        ``None`` when no call reported usage.

        Aligned with :class:`SqliteEventSink`: a finish without a
        matching start row is a no-op (the SQLite UPDATE would match
        zero rows) and is logged, so tests reproduce the sink's drop
        path here too.
        """
        with self._lock:
            for row in reversed(self.iterations):
                if row["run_id"] == run_id and row["number"] == number:
                    row["status"] = status
                    row["finished"] = created
                    row["steps"] = steps
                    row["tokens"] = tokens
                    return
            logger.warning(
                "iteration_finish without a start row: run_id=%s "
                "number=%d", run_id, number)

    # -- test helpers ------------------------------------------------------

    def kinds(self, iteration: int | None = None) -> list[str]:
        """The kinds of recorded events, optionally filtered by iteration."""
        with self._lock:
            return [
                event["kind"] for event in self.events
                if iteration is None or event["iteration"] == iteration
            ]

    def find(self, kind: str, iteration: int | None = None) -> dict | None:
        """The first event of ``kind`` (optionally in one iteration)."""
        with self._lock:
            for event in self.events:
                if event["kind"] == kind and (
                    iteration is None or event["iteration"] == iteration
                ):
                    return event
        return None


class SqliteEventSink:
    """Event sink writing into a goal database (the original schema).

    Events land in the ``events`` table (``seq``, ``iteration``, ``kind``,
    ``step``, ``payload`` JSON, ``created``); iteration lifecycle rows are
    kept in ``iterations``. The database is migrated to the current
    ``goal`` schema on construction, so a sink can be pointed at a fresh
    path in tests as well as at a card's real goal DB.
    """

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        conn = _migrations.connect(db_path)
        try:
            board_migrations.GOAL_SCHEMA.migrate(conn)
        finally:
            conn.close()

    def _write(self, statements: list[tuple[str, tuple]]) -> int:
        """Run one or more statements in a single transaction.

        Returns the rowcount of the last statement (the count the
        caller can check; ``-1`` when the statement reports none).
        """
        # WAL + synchronous=NORMAL (set by the factory): a COMMIT in the
        # default journal mode costs ~8ms (fsync per commit) on this
        # platform; in WAL/NORMAL it costs ~0.03ms. The engine emits an
        # event per step, so this is the hottest write path during a loop
        # run. The pragmas are set before BEGIN IMMEDIATE: the safety
        # level cannot change inside a transaction.
        conn = sqlite_conn.connect(self.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            cursor = None
            for sql, params in statements:
                cursor = conn.execute(sql, params)
            conn.execute("COMMIT")
            return cursor.rowcount if cursor is not None else -1
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        finally:
            conn.close()

    def emit(self, run_id: str, iteration: int, kind: str,
             step: int | None, payload: dict, created: float) -> None:
        self._write([(
            "INSERT INTO events (run_id, iteration, kind, step, payload, "
            "created) VALUES (?, ?, ?, ?, ?, ?)",
            (run_id, iteration, kind, step,
             json.dumps(payload, ensure_ascii=False), created),
        )])

    def iteration_start(self, run_id: str, number: int,
                        created: float) -> None:
        # Keyed on ``(run_id, number)`` (the unique index added by the
        # ``iterations.run_id`` migration), not on ``number`` alone: a
        # retry run redoes iteration numbers from 1, and the old
        # INSERT-OR-REPLACE-on-number write clobbered the previous
        # run's row. Plain INSERT: the engine never starts the same
        # iteration number twice inside one run, and a genuine
        # double-start under one run id is a data bug that must surface.
        self._write([(
            "INSERT INTO iterations "
            "(run_id, number, status, started, finished, steps, tokens) "
            "VALUES (?, ?, NULL, ?, NULL, NULL, NULL)",
            (run_id, number, created),
        )])

    def iteration_finish(self, run_id: str, number: int, status: str,
                         created: float,
                         steps: int | None = None,
                         tokens: int | None = None) -> None:
        """Persist the iteration's finish; ``tokens`` is the summed
        completion tokens across the iteration's calls, or
        ``None`` when no call reported usage.

        The UPDATE is keyed on ``(run_id, number)``: when no start
        row exists the finish matches zero rows and the write is a
        no-op. That is a data-integrity signal (the engine always
        starts an iteration before finishing it), so it is logged at
        warning and never raises — logging never changes control flow.
        """
        rowcount = self._write([(
            "UPDATE iterations SET status = ?, finished = ?, "
            "steps = COALESCE(?, steps), tokens = COALESCE(?, tokens) "
            "WHERE run_id = ? AND number = ?",
            (status, created, steps, tokens, run_id, number),
        )])
        if rowcount == 0:
            logger.warning(
                "iteration_finish matched no start row: run_id=%s "
                "number=%d", run_id, number)

    # -- read helpers (used by tests and, later, the API) ------------------

    def events(self, after_seq: int = 0) -> list[dict]:
        """All events with ``seq`` greater than ``after_seq``, in order."""
        conn = sqlite_conn.connect(self.db_path, mode="reader")
        try:
            rows = conn.execute(
                "SELECT seq, run_id, iteration, kind, step, payload, "
                "created FROM events WHERE seq > ? ORDER BY seq",
                (after_seq,),
            ).fetchall()
        finally:
            conn.close()
        return [
            {
                "seq": seq,
                "run_id": run_id,
                "iteration": iteration,
                "kind": kind,
                "step": step,
                "payload": json.loads(payload) if payload else {},
                "created": created,
            }
            for seq, run_id, iteration, kind, step, payload, created in rows
        ]

    def iterations(self) -> list[dict]:
        """All iteration rows, ordered by number."""
        conn = sqlite_conn.connect(self.db_path, mode="reader")
        try:
            rows = conn.execute(
                "SELECT run_id, number, status, started, finished, steps, "
                "tokens FROM iterations ORDER BY number"
            ).fetchall()
        finally:
            conn.close()
        return [
            {
                "run_id": run_id,
                "number": number,
                "status": status,
                "started": started,
                "finished": finished,
                "steps": steps,
                "tokens": tokens,
            }
            for run_id, number, status, started, finished, steps,
                tokens in rows
        ]

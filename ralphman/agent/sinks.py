"""Event sink for the review pipeline: events land in board.db.

The bounded agent runner (:mod:`ralphman.agent.runner`) emits its events
through an :class:`~ralphman.loop.sinks.EventSink`-shaped sink. This
module provides the pipeline implementation:

* :class:`PipelineEventSink` — writes rows into the board database's
  ``pipeline_events`` table (board schema migration 11,
  ``ralphman/migrations/board_migrations``), tagging every event with
  the run id and the current step id. The goal-database sink
  (:class:`~ralphman.loop.sinks.SqliteEventSink`) is untouched: the
  pipeline has its own tables in board.db.

The sink deliberately does NOT write the ``pipeline_runs`` /
``pipeline_steps`` lifecycle rows: those are the coordinator's
bookkeeping (goal 14). The sink only owns the event stream.

Thread safety mirrors :class:`~ralphman.loop.sinks.SqliteEventSink`: the
runner runs in its own thread while the server may read the same
database, so a connection is opened per write inside one
``BEGIN IMMEDIATE`` transaction.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import threading

try:
    from ralphman import migrations as _migrations
    from ralphman.migrations import board_migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations
    board_migrations = migrations.board_migrations
    _migrations = migrations

try:
    from tools import sqlite_conn
except ImportError:  # running with ralphman/ itself on sys.path (server)
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from tools import sqlite_conn


class PipelineEventSink:
    """Event sink writing into the board database's ``pipeline_events``.

    ``db_path`` is the board database (``data/board.db``); it is
    migrated to the current ``board`` schema on construction, so a sink
    can be pointed at a fresh path in tests as well as at the real board
    DB. ``run_id`` is the ``pipeline_runs`` row the events belong to;
    ``step_id`` is the current ``pipeline_steps`` row (``None`` until
    the coordinator sets one via :meth:`set_step`).
    """

    def __init__(self, db_path: str, run_id: int,
                 step_id: int | None = None) -> None:
        self.db_path = db_path
        self.run_id = run_id
        self.step_id = step_id
        conn = _migrations.connect(db_path)
        try:
            board_migrations.BOARD_SCHEMA.migrate(conn)
        finally:
            conn.close()

    def set_step(self, step_id: int | None) -> None:
        """Tag subsequent events with pipeline step ``step_id``."""
        self.step_id = step_id

    def _write(self, statements: list[tuple[str, tuple]]) -> None:
        """Run one or more statements in a single transaction."""
        # WAL + synchronous=NORMAL (set by the factory): same reasoning
        # as SqliteEventSink — the runner emits an event per step, so
        # this is the hottest write path during a pipeline run.
        conn = sqlite_conn.connect(self.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            for sql, params in statements:
                conn.execute(sql, params)
            conn.execute("COMMIT")
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        finally:
            conn.close()

    # -- EventSink protocol -------------------------------------------------

    def emit(self, iteration: int, kind: str, step: int | None,
             payload: dict, created: float) -> None:
        self._write([(
            "INSERT INTO pipeline_events "
            "(run_id, step_id, iteration, kind, step, payload, created) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (self.run_id, self.step_id, iteration, kind, step,
             json.dumps(payload, ensure_ascii=False), created),
        )])

    def iteration_start(self, number: int, created: float) -> None:
        # The pipeline has no per-iteration lifecycle table (the run and
        # step rows are the coordinator's); the engine already emits an
        # ``iteration_start`` event, so this is a no-op.
        pass

    def iteration_finish(self, number: int, status: str, created: float,
                         steps: int | None = None,
                         tokens: int | None = None) -> None:
        """No-op: the pipeline's lifecycle rows belong to the coordinator."""
        pass

    # -- read helpers (used by tests and, later, the API) ------------------

    def events(self, after_seq: int = 0) -> list[dict]:
        """All events with ``seq`` greater than ``after_seq``, in order."""
        conn = sqlite_conn.connect(self.db_path, mode="reader")
        try:
            rows = conn.execute(
                "SELECT seq, run_id, step_id, iteration, kind, step, "
                "payload, created FROM pipeline_events "
                "WHERE seq > ? ORDER BY seq",
                (after_seq,),
            ).fetchall()
        finally:
            conn.close()
        return [
            {
                "seq": seq,
                "run_id": run_id,
                "step_id": step_id,
                "iteration": iteration,
                "kind": kind,
                "step": step,
                "payload": json.loads(payload) if payload else {},
                "created": created,
            }
            for seq, run_id, step_id, iteration, kind, step, payload,
                created in rows
        ]

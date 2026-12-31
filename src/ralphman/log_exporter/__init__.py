#!/usr/bin/env python3
"""Log exporter: mirror goal-database events out to the ``.ralph`` tree.

SQLite is the source of truth for loop events (written by the v2 loop
engine via :class:`ralphman.loop.sinks.SqliteEventSink`). This module is the
sync component that mirrors those events into the filesystem layout the
existing Logs view reads::

    .ralph/<run-id>/config.json
    .ralph/<run-id>/iter-NN.jsonl
    .ralph/<run-id>/iter-NN.system.txt

Each folder is named ``<timestamp>--<run-id>``: the timestamp prefix is
derived from the card's ``started_at`` in the same ``%Y%m%d-%H%M%S-%f``
format the ``ralph/`` CLI uses (so exported runs sort and display like
manual ones), and the run_id suffix (``--`` separated) carries the loop
run's identity. The engine stamps a ``run_id`` on every event, and a
flush groups its events by that id, so one folder holds exactly one run's
events even when a flush spans a retry boundary. Events that carry no
run_id fall back to the card-derived timestamp folder (legacy shape) so
exports never collide.

Idempotency and crash safety
----------------------------

Each goal database carries an ``exported`` high-water mark (``last_seq``)
of events already flushed. A flush:

1. reads events with ``seq > last_seq``;
2. appends them to the run's ``iter-NN.jsonl`` files (and writes the
   ``iter-NN.system.txt`` / ``config.json`` side files);
3. advances ``last_seq`` to the highest exported ``seq`` — in the SAME
   transaction as the file writes' logical completion, so a crash between
   the file append and the mark update simply re-exports those events on
   the next pass (duplicates in the archive are possible only if the
   process dies mid-append; losing events is not possible).

The exporter never writes to ``events`` rows — it only reads them and
updates the ``exported`` mark.

Run mode
--------

Like the scheduler, the exporter runs as a daemon thread inside the
server process with a poll interval, started/stopped with the server.
:meth:`LogExporter.flush_once` performs a single synchronous pass and is
the entry point for tests and manual use.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import time
from datetime import datetime

try:
    import events as event_bus_module
    from ralphman.board import resolve_goal_db
    from ralphman.log_exporter.files import LogExporterFileWriter
    from ralphman.migrations import board_migrations
    from ralphman.migrations import registry as _migrations
    from ralphman.threaded_service import ThreadedService
except ImportError:  # running with ralphman/ itself on sys.path (server)
    # ``board_migrations`` lives in the migrations package, not directly on
    # sys.path, so import the package (which aliases the schema modules
    # under their bare names) and pull the module out of it.
    import os as _os
    import sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
    import events as event_bus_module
    from board import resolve_goal_db
    import migrations as _migrations
    board_migrations = _migrations.board_migrations
    # Import through the SAME package name the primary path uses, so
    # the base class (and the liveness registry it feeds) is one module
    # object even when both import styles meet in one process.
    from ralphman.log_exporter.files import LogExporterFileWriter
    from ralphman.threaded_service import ThreadedService

logger = logging.getLogger("ralphman.log-exporter")

#: How long the exporter thread sleeps between flush passes.
POLL_INTERVAL = 2.0

#: Default target root for exported runs. Only used when a caller does
#: not pass ``target_root``; production always passes
#: ``paths.RUNS_DIR``, which lives under the data dir (decision 10).
#: This fallback keeps the legacy source-root location for direct
#: LogExporter constructions that skip the paths module. (This module
#: lives one level deeper than the old flat file, so the ralphman
#: directory is ``dirname(__file__)`` and the workspace root is one
#: step above that.)
DEFAULT_TARGET_ROOT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))), ".ralph")

#: The SSE channel name for logs-screen live updates. The logs screen
#: attaches ``channel=runs`` while it is shown (see
#: ``static/js/runs.js``).
RUNS_CHANNEL = "runs"

#: The event type published on :data:`RUNS_CHANNEL` after a flush pass
#: appended new events to the ``.ralph`` tree. The payload names the
#: run whose folder changed; the client refetches the runs list on
#: receipt (server authoritative).
RUNS_UPDATED_EVENT = "runs_updated"

#: Separator between the timestamp prefix and the run_id suffix of an
#: exported run folder name. The timestamp format contains no ``-`` at
#: this position (only ``%Y%m%d-%H%M%S-%f``), so ``--`` is unambiguous.
RUN_FOLDER_SEPARATOR = "--"


def format_run_id(epoch: float) -> str:
    """Format a ``time.time()`` stamp as a run folder id.

    Matches the ``ralph/`` CLI's ``%Y%m%d-%H%M%S-%f`` format so exported
    runs sort and display like manual ones.
    """
    return datetime.fromtimestamp(epoch).strftime("%Y%m%d-%H%M%S-%f")


def format_run_folder(timestamp: float, run_id: str | None) -> str:
    """One exported run folder name: ``<timestamp>--<run-id>``.

    A ``run_id`` of ``None`` (events that carry no run attribution)
    yields the bare timestamp folder — the legacy shape — so exports
    never collide and legacy folders keep rendering unchanged.
    """
    prefix = format_run_id(timestamp)
    if not run_id:
        return prefix
    return prefix + RUN_FOLDER_SEPARATOR + run_id


class LogExporter(ThreadedService, LogExporterFileWriter):
    """Sync goal-database events into the ``.ralph`` filesystem tree.

    ``store`` is a :class:`~ralphman.board.BoardStore` (used to enumerate
    cards and their goal databases); ``target_root`` is the ``.ralph``
    directory to write into (default: ``<workspace>/.ralph``).
    """

    def __init__(self, store, target_root: str = None,
                 poll_interval: float = POLL_INTERVAL, health_bus=None):
        super().__init__(name="ralphman-log-exporter",
                         poll_interval=poll_interval,
                         health_bus=health_bus)
        self.store = store
        self.target_root = target_root or DEFAULT_TARGET_ROOT
        # Health bookkeeping: the last event seq exported and how many
        # events the most recent pass flushed. Cheap in-memory counters
        # read by the heartbeat payload.
        self._last_processed_seq: int | None = None
        self._last_pass_exported = 0

    # -- lifecycle ----------------------------------------------------------

    def _work_once(self) -> None:
        """One exporter pass: flush every pending event."""
        self.flush_once()

    def _health_data(self) -> dict:
        """The heartbeat payload: mirror position, lag, and counters.

        Cheap reads only (local SQLite); a lookup failure degrades to
        ``None`` fields rather than breaking the pass. ``lag`` is the
        mirror's behind-ness: the highest unexported event seq across
        all goal databases minus the exporter's high-water mark.
        """
        data = {
            "cursor": None,
            "latest_seq": None,
            "lag": None,
            "last_processed_seq": self._last_processed_seq,
            "exported_count": self._last_pass_exported,
        }
        try:
            for card in self.store.list_cards():
                goal_db = resolve_goal_db(card.get("goal_db"), card.get("id"))
                if not goal_db or not os.path.isfile(goal_db):
                    continue
                conn = _migrations.connect(goal_db, timeout=30)
                try:
                    last_seq = self._get_last_seq(conn)
                    latest = conn.execute(
                        "SELECT COALESCE(MAX(seq), 0) FROM events"
                    ).fetchone()[0]
                finally:
                    conn.close()
                if data["cursor"] is None or last_seq < data["cursor"]:
                    data["cursor"] = last_seq
                if data["latest_seq"] is None or latest > data["latest_seq"]:
                    data["latest_seq"] = latest
        except Exception:  # noqa: BLE001 - health data is informational
            logger.debug("log exporter: health data lookup failed",
                         exc_info=True)
        if data["cursor"] is not None and data["latest_seq"] is not None:
            data["lag"] = max(0, data["latest_seq"] - data["cursor"])
        return data

    def _on_stopped(self) -> None:
        """Final flush after the thread stops.

        Events from a loop that just finished are on disk before
        shutdown completes; a failing flush must never raise during
        shutdown.
        """
        try:
            self.flush_once()
        except Exception:  # noqa: BLE001 - shutdown must not raise
            pass

    # -- flushing -----------------------------------------------------------

    def flush_once(self) -> int:
        """Export every pending event across all goal databases.

        Returns the total number of events exported. Errors on one goal
        database do not stop the others; they are reported on the next
        pass (the high-water mark only advances on success).
        """
        exported = 0
        for card in self.store.list_cards():
            goal_db = resolve_goal_db(card.get("goal_db"), card.get("id"))
            if not goal_db or not os.path.isfile(goal_db):
                continue
            try:
                count = self._flush_goal_db(goal_db, card)
            except Exception:  # noqa: BLE001 - retry on the next pass
                # The retry stays, but log so a persistently
                # failing goal db is diagnosable.
                logger.warning("log exporter: flush failed for goal db %s; "
                               "will retry on the next pass",
                               goal_db, exc_info=True)
                continue
            exported += count
        # Health bookkeeping: how many events this pass flushed, and
        # the highest high-water mark across the goal databases (the
        # last event seq exported; read by the heartbeat payload).
        self._last_pass_exported = exported
        if exported:
            self._last_processed_seq = self._max_exported_seq()
            # One lightweight notify per pass that actually wrote rows —
            # never per event, so a busy loop stays quiet on the wire.
            # The client refetches the runs list on receipt (server
            # authoritative); the export above is the durable operation
            # and the publish is best-effort alongside it.
            self._publish_runs_updated()
        return exported

    def _publish_runs_updated(self) -> None:
        """Fan a ``runs_updated`` notify onto the ``runs`` SSE channel.

        Best-effort: a failed publish is logged at debug and never
        breaks the export (the file writes are the durable operation;
        the logs view simply misses one live update and picks the new
        rows up on its next show or Refresh — AGENTS.md failure-logging
        discipline).
        """
        try:
            event_bus_module.bus.publish(
                RUNS_CHANNEL, RUNS_UPDATED_EVENT,
                {"runId": None, "lastSeq": self._last_processed_seq})
        except Exception:  # noqa: BLE001 - notify is secondary
            logger.debug(
                "log exporter: failed to publish %s on the %r SSE channel",
                RUNS_UPDATED_EVENT, RUNS_CHANNEL, exc_info=True)

    def _max_exported_seq(self) -> int | None:
        """The highest ``exported.last_seq`` across all goal databases.

        Best-effort: a lookup failure yields ``None`` (the heartbeat
        simply reports no last-processed seq) and is logged at debug.
        """
        highest = None
        try:
            for card in self.store.list_cards():
                goal_db = resolve_goal_db(card.get("goal_db"), card.get("id"))
                if not goal_db or not os.path.isfile(goal_db):
                    continue
                conn = _migrations.connect(goal_db, timeout=30)
                try:
                    last_seq = self._get_last_seq(conn)
                finally:
                    conn.close()
                if highest is None or last_seq > highest:
                    highest = last_seq
        except Exception:  # noqa: BLE001 - health data is informational
            logger.debug("log exporter: last-processed lookup failed",
                         exc_info=True)
            return None
        return highest

    def _flush_goal_db(self, goal_db: str, card: dict) -> int:
        """Export one goal database's pending events. Returns the count.

        The pending events are grouped by their ``run_id`` so each run
        lands in its own folder: a flush spanning a retry boundary
        (late-flushed events from the previous run) writes both runs'
        folders correctly. Events with no run_id all share the
        card-derived fallback folder.
        """
        conn = _migrations.connect(goal_db, timeout=30)
        try:
            board_migrations.GOAL_SCHEMA.migrate(conn)
            last_seq = self._get_last_seq(conn)
            rows = conn.execute(
                "SELECT seq, iteration, kind, step, payload, created, "
                "run_id FROM events WHERE seq > ? ORDER BY seq",
                (last_seq,),
            ).fetchall()
            if not rows:
                return 0
            events = [
                {
                    "seq": seq,
                    "iteration": iteration,
                    "kind": kind,
                    "step": step,
                    "payload": json.loads(payload) if payload else {},
                    "created": created,
                    "run_id": run_id,
                }
                for seq, iteration, kind, step, payload, created, run_id
                in rows
            ]
            # Group by run_id, preserving first-seen order; a flush
            # spanning two runs therefore writes two folders, and each
            # folder's iter-NN numbering starts at its own 1.
            groups: dict = {}
            for event in events:
                groups.setdefault(event["run_id"], []).append(event)
            for run_id, group in groups.items():
                run_dir = self._run_dir(card, run_id)
                os.makedirs(run_dir, exist_ok=True)
                self._write_side_files(run_dir, card, group, run_id)
                self._append_events(run_dir, group)
            new_last_seq = events[-1]["seq"]
            conn.execute(
                "INSERT INTO exported (id, last_seq) VALUES (1, ?) "
                "ON CONFLICT(id) DO UPDATE SET last_seq = excluded.last_seq",
                (new_last_seq,),
            )
            conn.commit()
            return len(events)
        finally:
            conn.close()

    @staticmethod
    def _get_last_seq(conn) -> int:
        row = conn.execute(
            "SELECT last_seq FROM exported WHERE id = 1").fetchone()
        return row[0] if row else 0

    def _run_dir(self, card: dict, run_id: str | None = None) -> str:
        """The run folder for a card (and optionally one of its runs).

        The timestamp prefix comes from ``started_at``; when ``run_id``
        is given it is appended after the separator so the folder carries
        the run's identity (see :func:`format_run_folder`).
        """
        started = card.get("started_at")
        if started is None:
            # A card whose loop never started still gets a stable folder
            # (derived from creation time) so exports never collide.
            started = card.get("created") or time.time()
        return os.path.join(self.target_root,
                            format_run_folder(started, run_id))


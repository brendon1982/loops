#!/usr/bin/env python3
"""Log exporter: mirror goal-database events out to the ``.ralph`` tree.

SQLite is the source of truth for loop events (written by the v2 loop
engine via :class:`ralphman.loop.sinks.SqliteEventSink`). This module is the
sync component that mirrors those events into the filesystem layout the
existing Logs view reads::

    .ralph/<run-id>/config.json
    .ralph/<run-id>/iter-NN.jsonl
    .ralph/<run-id>/iter-NN.system.txt

The run id is derived from the card's ``started_at`` timestamp in the
same ``%Y%m%d-%H%M%S-%f`` format the ``ralph/`` CLI uses, so exported
runs sort and display exactly like manual ones.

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
    import migrations as _migrations
    board_migrations = _migrations.board_migrations
    # Import through the SAME package name the primary path uses, so
    # the base class (and the liveness registry it feeds) is one module
    # object even when both import styles meet in one process.
    from ralphman.threaded_service import ThreadedService

logger = logging.getLogger("ralphman.log-exporter")

#: How long the exporter thread sleeps between flush passes.
POLL_INTERVAL = 2.0

#: Default target root for exported runs (``<workspace>/.ralph``).
DEFAULT_TARGET_ROOT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".ralph")

#: Keys of the exported ``config.json``, in the ``ralph/main.py`` order.
_CONFIG_KEYS = (
    "base_url", "model", "workspace", "shell",
    "max_iterations", "max_steps", "progress_steps",
    "command_timeout", "max_output", "max_tokens",
    "poll_interval", "kill_grace_timeout", "taskkill_timeout",
    "max_write_size", "max_edit_hunks",
    "duplicate_warn_at", "duplicate_block_at", "duplicate_stop_at",
)


def format_run_id(epoch: float) -> str:
    """Format a ``time.time()`` stamp as a run folder id.

    Matches the ``ralph/`` CLI's ``%Y%m%d-%H%M%S-%f`` format so exported
    runs sort and display like manual ones.
    """
    return datetime.fromtimestamp(epoch).strftime("%Y%m%d-%H%M%S-%f")


def _to_event(row: dict) -> dict:
    """Convert one ``events`` row into the ``.ralph`` JSONL event shape.

    The output matches the format ``ralph/iteration.py`` writes, so the
    Logs view renders exported runs without changes:

    * ``model_message`` becomes ``assistant`` with ``content`` and
      ``tool_calls`` (the engine's normalised call dicts, re-serialised
      as the ``arguments`` JSON strings the old loop wrote);
    * ``tool_call`` is skipped by the exporter (the ``assistant`` event
      built from ``model_message`` already carries the turn's calls);
    * ``system_prompt`` is not an event: it becomes the iteration's
      ``iter-NN.system.txt`` side file.
    """
    kind = row["kind"]
    payload = row["payload"] or {}
    # ``model_message`` is the engine's name for what the old loop
    # logged as ``assistant``; the Logs view renders the latter.
    event = {"event": "assistant" if kind == "model_message" else kind,
             "iteration": row["iteration"]}
    if row["step"] is not None:
        event["step"] = row["step"]
    if kind == "model_message":
        event["content"] = payload.get("content", "")
        calls = []
        for call in payload.get("tool_calls") or []:
            function = call.get("function") or {}
            arguments = function.get("arguments")
            if isinstance(arguments, (dict, list)):
                arguments = json.dumps(arguments, ensure_ascii=False)
            calls.append({
                "id": call.get("id"),
                "type": call.get("type", "function"),
                "function": {
                    "name": function.get("name"),
                    "arguments": arguments,
                },
            })
        event["tool_calls"] = calls
        # Carry usage through exactly like ``ralph/iteration.py`` does
        # for native runs (``message.get("usage")``): the key is always
        # present, ``None`` when the payload has no usage, so exported
        # and native ``assistant`` events stay shape-identical.
        event["usage"] = payload.get("usage")
    elif kind == "tool_call":
        # Folded into the assistant event by the exporter; never emitted
        # on its own.
        event["call_id"] = payload.get("call_id")
        event["name"] = payload.get("name")
        event["command"] = payload.get("command")
    else:
        for key, value in payload.items():
            event[key] = value
    return event


class LogExporter(ThreadedService):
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
                goal_db = card.get("goal_db")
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
            goal_db = card.get("goal_db")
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
        return exported

    def _max_exported_seq(self) -> int | None:
        """The highest ``exported.last_seq`` across all goal databases.

        Best-effort: a lookup failure yields ``None`` (the heartbeat
        simply reports no last-processed seq) and is logged at debug.
        """
        highest = None
        try:
            for card in self.store.list_cards():
                goal_db = card.get("goal_db")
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
        """Export one goal database's pending events. Returns the count."""
        conn = _migrations.connect(goal_db, timeout=30)
        try:
            board_migrations.GOAL_SCHEMA.migrate(conn)
            last_seq = self._get_last_seq(conn)
            rows = conn.execute(
                "SELECT seq, iteration, kind, step, payload, created "
                "FROM events WHERE seq > ? ORDER BY seq",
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
                }
                for seq, iteration, kind, step, payload, created in rows
            ]
            run_dir = self._run_dir(card)
            os.makedirs(run_dir, exist_ok=True)
            self._write_side_files(run_dir, card, events)
            self._append_events(run_dir, events)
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

    def _run_dir(self, card: dict) -> str:
        """The run folder for a card, derived from its ``started_at``."""
        started = card.get("started_at")
        if started is None:
            # A card whose loop never started still gets a stable folder
            # (derived from creation time) so exports never collide.
            started = card.get("created") or time.time()
        return os.path.join(self.target_root, format_run_id(started))

    # -- file writing -------------------------------------------------------

    def _write_side_files(self, run_dir: str, card: dict,
                          events: list[dict]) -> None:
        """Write ``config.json`` and any ``iter-NN.system.txt`` files.

        Both are rewritten from the current event batch when the source
        data is present; existing files are otherwise left untouched so
        a re-export never clobbers what a previous pass wrote.
        """
        config_path = os.path.join(run_dir, "config.json")
        if not os.path.isfile(config_path):
            config = self._build_config(card)
            if config is not None:
                with open(config_path, "w", encoding="utf-8") as handle:
                    handle.write(json.dumps(config, indent=2) + "\n")
        seen = set()
        for event in events:
            if event["kind"] != "system_prompt" or event["iteration"] is None:
                continue
            number = event["iteration"]
            if number in seen:
                continue
            seen.add(number)
            path = os.path.join(run_dir, "iter-%02d.system.txt" % number)
            if os.path.isfile(path):
                continue
            content = event["payload"].get("content", "")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(content)

    def _build_config(self, card: dict) -> dict | None:
        """Build the run's ``config.json`` content, or None if unavailable.

        The values come from the card's workspace and the current loop
        settings (the same source the scheduler builds the engine's
        settings from). The duplicate thresholds are constants shared
        with ``shared/constants.py``.
        """
        try:
            from shared.constants import (
                DUPLICATE_BLOCK_AT,
                DUPLICATE_STOP_AT,
                DUPLICATE_WARN_AT,
            )
            from ralphman.loop.settings import Settings
        except ImportError:  # pragma: no cover - packaging guard
            return None
        try:
            from ralphman import server as server_module
            data = server_module.get_settings()
        except Exception:  # noqa: BLE001 - settings are best-effort
            data = {}
        settings = Settings()
        for name in ("base_url", "model", "max_iterations", "max_steps",
                     "progress_steps", "command_timeout", "max_output",
                     "max_tokens", "poll_interval", "kill_grace_timeout",
                     "taskkill_timeout", "max_write_size", "max_edit_hunks",
                     "interval"):
            value = data.get(_SETTINGS_KEY_FOR[name])
            if value is not None:
                setattr(settings, name, value)
        workspace = card.get("workspace") or ""
        config = {
            "base_url": settings.base_url,
            "model": settings.model,
            "workspace": workspace,
            "shell": None,
            "max_iterations": settings.max_iterations,
            "max_steps": settings.max_steps,
            "progress_steps": settings.progress_steps,
            "command_timeout": settings.command_timeout,
            "max_output": settings.max_output,
            "max_tokens": settings.max_tokens,
            "poll_interval": settings.poll_interval,
            "kill_grace_timeout": settings.kill_grace_timeout,
            "taskkill_timeout": settings.taskkill_timeout,
            "max_write_size": settings.max_write_size,
            "max_edit_hunks": settings.max_edit_hunks,
            "duplicate_warn_at": DUPLICATE_WARN_AT,
            "duplicate_block_at": DUPLICATE_BLOCK_AT,
            "duplicate_stop_at": DUPLICATE_STOP_AT,
        }
        return {key: config[key] for key in _CONFIG_KEYS}

    def _append_events(self, run_dir: str, events: list[dict]) -> None:
        """Append the batch's events into per-iteration JSONL files.

        ``tool_call`` events are skipped (the ``assistant`` event built
        from ``model_message`` already carries the turn's calls, matching
        the old loop's one-assistant-event-per-turn shape);
        ``system_prompt`` events are skipped (they live in the side
        files). Events with no iteration number go to ``iter-00.jsonl``.
        """
        handles: dict = {}
        try:
            for event in events:
                kind = event["kind"]
                if kind == "system_prompt":
                    continue
                number = event["iteration"] or 0
                if kind == "tool_call":
                    # Skipped: the engine's ``model_message`` already
                    # carries the turn's tool calls, and the old loop
                    # logged one assistant event per turn with the calls
                    # embedded — a separate tool_call line would
                    # duplicate them.
                    continue
                if kind == "model_message":
                    self._write_line(handles, run_dir, number,
                                     _to_event(event))
                    continue
                self._write_line(handles, run_dir, number, _to_event(event))
        finally:
            for handle in handles.values():
                handle.close()

    @staticmethod
    def _write_line(handles: dict, run_dir: str, number: int,
                    event: dict) -> None:
        """Append one event line, opening the iteration file on demand.

        File handles are cached per iteration number.
        """
        handle = handles.get(number)
        if handle is None:
            path = os.path.join(run_dir, "iter-%02d.jsonl" % number)
            handle = open(path, "a", encoding="utf-8")
            handles[number] = handle
        handle.write(json.dumps(event, ensure_ascii=False) + "\n")


#: Maps the exported config keys onto the settings-store JSON keys.
_SETTINGS_KEY_FOR = {
    "base_url": "baseUrl",
    "model": "model",
    "max_iterations": "maxIterations",
    "max_steps": "maxSteps",
    "progress_steps": "progressSteps",
    "command_timeout": "commandTimeout",
    "max_output": "maxOutput",
    "max_tokens": "maxTokens",
    "poll_interval": "pollInterval",
    "kill_grace_timeout": "killGraceTimeout",
    "taskkill_timeout": "taskkillTimeout",
    "max_write_size": "maxWriteSize",
    "max_edit_hunks": "maxEditHunks",
    "interval": "interval",
}
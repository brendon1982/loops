#!/usr/bin/env python3
"""The :class:`EventLog` durable producer-consumer log (goal 27).

One :class:`EventLog` instance per board database file: producers
append rows to ``events_log`` (and fan events out on the in-memory
bus), consumers read past their per-consumer cursor in
``event_cursors`` and acknowledge with a high-water mark, and
retention prunes rows beyond the age/row-count window. See the
:mod:`events_log` package docstring for the full design notes.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time

try:
    from tools import sqlite_conn
except ImportError:  # running with ralphman/ itself on sys.path (server)
    # The workspace root is not on sys.path in server mode; add it so
    # ``tools`` (which must stay importable without ralphman/) resolves.
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))))
    from tools import sqlite_conn

try:
    import events as event_bus_module
except ImportError:  # running with ralphman/ itself on sys.path
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    import events as event_bus_module

from .constants import (
    MAX_ROWS,
    PRUNE_INTERVAL_SECONDS,
    RETENTION_DAYS,
)

#: The process-wide default database path (``data/board.db``), resolved
#: lazily through ``paths`` when available so tests can reconfigure.
_lock = threading.Lock()
_last_prune = 0.0


def _default_db_path() -> str:
    """Resolve the board database path (``paths.BOARD_DB_FILE``)."""
    try:
        import paths
        return paths.BOARD_DB_FILE
    except ImportError:
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return os.path.join(here, "data", "board.db")


class EventLog:
    """A durable producer-consumer log over one board database file.

    One instance per database file; the module-level :func:`publish` /
    :func:`read_events` / :func:`ack` helpers use a process-wide default
    instance keyed by database path. All methods are safe to call from
    multiple threads (SQLite serialises the writes; the busy timeout
    covers the racing-process case).
    """

    def __init__(self, db_path: str = None, journal_mode: str = None,
                 retention_days: float = RETENTION_DAYS,
                 max_rows: int = MAX_ROWS):
        self.db_path = db_path or _default_db_path()
        # Test-only seam (see tools/sqlite_conn.py): None keeps WAL.
        self.journal_mode = journal_mode
        self.retention_days = retention_days
        self.max_rows = max_rows

    # -- producers ----------------------------------------------------------

    def publish(self, channel: str, event_type: str, payload: dict,
                bus: "event_bus_module.EventBus" = None) -> int:
        """Write one durable log row and fan the event out on the bus.

        The row insert and the bus fan-out are one step: the row is
        committed first, then the event goes to the in-memory bus, so a
        consumer never sees a transition the log missed. Returns the
        new ``seq``.

        ``bus`` defaults to the process-wide :mod:`events` bus; tests
        may pass their own.
        """
        if bus is None:
            bus = event_bus_module.bus
        now = time.time()
        row = json.dumps(payload, default=str)
        with _lock:
            conn = sqlite_conn.connect(self.db_path,
                                       journal_mode=self.journal_mode)
            try:
                conn.execute("BEGIN IMMEDIATE")
                cur = conn.execute(
                    "INSERT INTO events_log (channel, type, payload, "
                    "created) VALUES (?, ?, ?, ?)",
                    (channel, event_type, row, now))
                seq = int(cur.lastrowid)
                conn.execute("COMMIT")
            except BaseException:
                with _suppress():
                    conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()
        # The durable row is committed; now the in-memory fan-out.
        bus.publish(channel, event_type, payload)
        self._maybe_prune(now)
        return seq

    def publish_transition(self, topic: str, payload: dict,
                           bus: "event_bus_module.EventBus" = None) -> int:
        """Publish a state-transition event on an internal topic.

        The payload's ``type`` field defaults to the topic name so bus
        subscribers can filter on it.
        """
        wrapped = dict(payload or {})
        wrapped.setdefault("type", topic)
        return self.publish(topic, topic, wrapped, bus=bus)

    # -- consumers ------------------------------------------------------------

    def read_events(self, consumer: str, after_seq: int = None,
                   channel: str = None, limit: int = None) -> list[dict]:
        """Read every log row after the consumer's cursor.

        The read position defaults to the consumer's stored cursor
        (``event_cursors.last_seq``; 0 when unknown) — pass ``after_seq``
        explicitly to read from a different position (e.g. a replay).
        Reading does NOT advance the cursor: the consumer acknowledges
        with :meth:`ack` (at-least-once: a consumer that crashes before
        acking re-reads the events). A cursor that falls behind the
        pruned window is clamped forward to the oldest surviving row
        (the documented reset policy: never stuck on deleted rows).

        Returns a list of ``{"seq", "channel", "type", "payload",
        "created"}`` dicts (``payload`` decoded from JSON), oldest
        first. ``type`` is the durable event-type column (goal 85);
        pre-migration rows (``NULL``) and producers that only stamp the
        payload fall back to ``payload["type"]``.
        """
        conn = sqlite_conn.connect(self.db_path, mode="reader",
                                   journal_mode=self.journal_mode)
        try:
            if after_seq is None:
                after_seq = self._get_cursor(conn, consumer)
            after_seq = self._clamp_cursor(conn, consumer, after_seq)
            sql = "SELECT seq, channel, type, payload, created " \
                "FROM events_log "
            params: list = []
            if channel is not None:
                sql += "WHERE channel = ? AND seq > ? "
                params = [channel, after_seq]
            else:
                sql += "WHERE seq > ? "
                params = [after_seq]
            sql += "ORDER BY seq"
            if limit is not None:
                sql += " LIMIT ?"
                params.append(int(limit))
            rows = conn.execute(sql, params).fetchall()
            events = []
            for r in rows:
                payload = json.loads(r["payload"])
                events.append({
                    "seq": r["seq"], "channel": r["channel"],
                    # Goal 85 parity: the column is the durable source
                    # of truth; fall back to the payload stamp (goal 82
                    # producers, ``publish_transition``) for rows
                    # written before the column existed.
                    "type": r["type"] or payload.get("type"),
                    "payload": payload,
                    "created": r["created"]})
            return events
        finally:
            conn.close()

    def ack(self, consumer: str, seq: int) -> None:
        """Advance ``consumer``'s cursor to ``seq`` (high-water mark).

        The cursor never moves backwards.
        """
        conn = sqlite_conn.connect(self.db_path,
                                   journal_mode=self.journal_mode)
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT INTO event_cursors (consumer, last_seq, updated) "
                "VALUES (?, ?, ?) "
                "ON CONFLICT(consumer) DO UPDATE SET "
                "last_seq = MAX(last_seq, excluded.last_seq), "
                "updated = excluded.updated",
                (consumer, int(seq), time.time()))
            conn.execute("COMMIT")
        except BaseException:
            with _suppress():
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def get_cursor(self, consumer: str) -> int:
        """The consumer's current high-water mark (0 if unknown)."""
        conn = sqlite_conn.connect(self.db_path, mode="reader",
                                   journal_mode=self.journal_mode)
        try:
            return self._get_cursor(conn, consumer)
        finally:
            conn.close()

    # -- dead letter (goal 85) ------------------------------------------------

    def dead_letter(self, consumer: str, row: dict, attempts: int,
                   error: str) -> None:
        """Record one unhandleable row in the ``dead_letter`` table.

        Called by a consumer that failed to handle a row past the retry
        bound (goal 85): the row is parked here (keyed by
        ``(consumer, seq)`` — a re-park updates the counters) so the
        consumer's cursor can advance past it. The original
        channel/type/payload travel with the row for diagnosis.
        """
        conn = sqlite_conn.connect(self.db_path,
                                   journal_mode=self.journal_mode)
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT INTO dead_letter (consumer, seq, channel, type, "
                "payload, attempts, error, created) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(consumer, seq) DO UPDATE SET "
                "attempts = excluded.attempts, "
                "error = excluded.error, created = excluded.created",
                (consumer, int(row["seq"]), row.get("channel"),
                 row.get("type"),
                 json.dumps(row.get("payload") or {}, default=str),
                 int(attempts), str(error)[:2000], time.time()))
            conn.execute("COMMIT")
        except BaseException:
            with _suppress():
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def dead_letters(self, consumer: str = None) -> list[dict]:
        """The parked dead-letter rows, oldest first (diagnostics/tests)."""
        conn = sqlite_conn.connect(self.db_path, mode="reader",
                                   journal_mode=self.journal_mode)
        try:
            sql = ("SELECT id, consumer, seq, channel, type, payload, "
                   "attempts, error, created FROM dead_letter ")
            params: list = []
            if consumer is not None:
                sql += "WHERE consumer = ? "
                params = [consumer]
            sql += "ORDER BY id"
            rows = conn.execute(sql, params).fetchall()
            return [{"id": r["id"], "consumer": r["consumer"],
                     "seq": r["seq"], "channel": r["channel"],
                     "type": r["type"],
                     "payload": json.loads(r["payload"]),
                     "attempts": r["attempts"], "error": r["error"],
                     "created": r["created"]} for r in rows]
        finally:
            conn.close()

    # -- read-only views (goal 86: the Events screen) -----------------------

    def recent_rows(self, limit: int = 500, channel: str = None,
                    after_seq: int = None) -> list[dict]:
        """Recent durable-log rows, newest last (read-only, goal 86).

        Same row shape as :meth:`read_events` (``seq``, ``channel``,
        ``type``, decoded ``payload``, ``created``) but with no consumer
        cursor involved: ``after_seq`` filters directly (``None`` reads
        from the start of the surviving window) and the rows come back
        oldest first (newest last). ``limit`` caps the newest rows
        returned (the query orders by ``seq DESC`` and the result is
        reversed, so a small limit still returns the newest rows).
        """
        conn = sqlite_conn.connect(self.db_path, mode="reader",
                                   journal_mode=self.journal_mode)
        try:
            sql = "SELECT seq, channel, type, payload, created " \
                "FROM events_log "
            params: list = []
            clauses = []
            if channel is not None:
                clauses.append("channel = ?")
                params.append(channel)
            if after_seq is not None:
                clauses.append("seq > ?")
                params.append(int(after_seq))
            if clauses:
                sql += "WHERE " + " AND ".join(clauses) + " "
            sql += "ORDER BY seq DESC LIMIT ?"
            params.append(int(limit))
            rows = conn.execute(sql, params).fetchall()
            rows.reverse()  # newest last, matching read_events ordering
            events = []
            for r in rows:
                payload = json.loads(r["payload"])
                events.append({
                    "seq": r["seq"], "channel": r["channel"],
                    "type": r["type"] or payload.get("type"),
                    "payload": payload,
                    "created": r["created"]})
            return events
        finally:
            conn.close()

    def cursors(self) -> dict:
        """Every consumer cursor as ``{consumer: last_seq}`` (read-only)."""
        conn = sqlite_conn.connect(self.db_path, mode="reader",
                                   journal_mode=self.journal_mode)
        try:
            rows = conn.execute(
                "SELECT consumer, last_seq FROM event_cursors "
                "ORDER BY consumer").fetchall()
            return {str(r["consumer"]): int(r["last_seq"]) for r in rows}
        finally:
            conn.close()

    def _get_cursor(self, conn, consumer: str) -> int:
        row = conn.execute(
            "SELECT last_seq FROM event_cursors WHERE consumer = ?",
            (consumer,)).fetchone()
        return int(row["last_seq"]) if row else 0

    def latest_seq(self) -> int:
        """The highest ``seq`` in the log (0 when empty)."""
        conn = sqlite_conn.connect(self.db_path, mode="reader",
                                   journal_mode=self.journal_mode)
        try:
            row = conn.execute(
                "SELECT MAX(seq) AS m FROM events_log").fetchone()
            return int(row["m"] or 0)
        finally:
            conn.close()

    def oldest_seq(self) -> int:
        """The lowest surviving ``seq`` in the log (0 when empty)."""
        conn = sqlite_conn.connect(self.db_path, mode="reader",
                                   journal_mode=self.journal_mode)
        try:
            row = conn.execute(
                "SELECT MIN(seq) AS m FROM events_log").fetchone()
            return int(row["m"]) if row and row["m"] is not None else 0
        finally:
            conn.close()

    def list_consumers(self) -> list[str]:
        """Every consumer name with a cursor row, sorted."""
        conn = sqlite_conn.connect(self.db_path, mode="reader",
                                   journal_mode=self.journal_mode)
        try:
            rows = conn.execute(
                "SELECT consumer FROM event_cursors ORDER BY consumer").fetchall()
            return [str(r["consumer"]) for r in rows]
        finally:
            conn.close()

    def reset_lagging_cursors(self) -> dict:
        """Startup cursor hygiene (goal 33): reset cursors behind pruning.

        Validates every consumer cursor against the pruned window and
        applies the documented reset rule (goal 27): a cursor that
        points at deleted rows is clamped forward to the oldest
        surviving ``seq`` minus one, so the consumer re-reads from the
        oldest surviving row and never stays stuck on rows that no
        longer exist. Cursors inside the window (or ahead of it) are
        left untouched.

        Returns ``{consumer: {"from": old_seq, "to": new_seq}}`` for
        the cursors that were reset (empty when nothing lagged).
        """
        conn = sqlite_conn.connect(self.db_path,
                                   journal_mode=self.journal_mode)
        try:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(
                "SELECT consumer, last_seq FROM event_cursors").fetchall()
            row = conn.execute(
                "SELECT MIN(seq) AS m FROM events_log").fetchone()
            oldest = int(row["m"]) if row and row["m"] is not None else 0
            reset = {}
            if oldest:
                floor = oldest - 1
                for r in rows:
                    if int(r["last_seq"]) < floor:
                        conn.execute(
                            "UPDATE event_cursors SET last_seq = ?, "
                            "updated = ? WHERE consumer = ?",
                            (floor, time.time(), r["consumer"]))
                        reset[r["consumer"]] = {
                            "from": int(r["last_seq"]), "to": floor}
            conn.execute("COMMIT")
            return reset
        except BaseException:
            with _suppress():
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    # -- retention ------------------------------------------------------------

    def prune(self, now: float = None) -> int:
        """Delete rows beyond the retention window; return rows deleted.

        Policy (documented): rows older than ``retention_days`` days,
        and rows beyond the newest ``max_rows`` rows, are removed.
        Consumer cursors are NOT rewritten here — a cursor that falls
        behind the pruned window is clamped forward by
        :meth:`read_events` (the reset policy), so a lagging consumer
        is never stuck.
        """
        now = time.time() if now is None else now
        cutoff = now - self.retention_days * 86400.0
        conn = sqlite_conn.connect(self.db_path,
                                   journal_mode=self.journal_mode)
        try:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                "DELETE FROM events_log WHERE created < ?", (cutoff,))
            deleted = cur.rowcount or 0
            # Row-count cap: keep only the newest ``max_rows`` rows.
            cur = conn.execute(
                "DELETE FROM events_log WHERE seq <= ("
                "  SELECT seq FROM events_log ORDER BY seq DESC "
                "  LIMIT 1 OFFSET ?)",
                (int(self.max_rows),))
            deleted += cur.rowcount or 0
            conn.execute("COMMIT")
            return deleted
        except BaseException:
            with _suppress():
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def _maybe_prune(self, now: float) -> None:
        """Prune at most once per ``PRUNE_INTERVAL_SECONDS``."""
        global _last_prune
        with _lock:
            if now - _last_prune < PRUNE_INTERVAL_SECONDS:
                return
            _last_prune = now
        try:
            self.prune(now)
        except sqlite3.Error:
            pass  # pruning is best-effort; the log keeps growing

    def _clamp_cursor(self, conn, consumer: str, after_seq: int) -> int:
        """Clamp ``after_seq`` forward past pruned rows (reset policy).

        A consumer whose cursor points at deleted rows is reset to the
        oldest surviving ``seq`` (so it re-reads from there), never
        left stuck on rows that no longer exist.
        """
        row = conn.execute(
            "SELECT MIN(seq) AS m FROM events_log").fetchone()
        oldest = int(row["m"]) if row and row["m"] is not None else 0
        return max(after_seq, oldest - 1) if oldest else after_seq


class _suppress:
    """Swallow errors from ROLLBACK when no transaction is active."""

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return exc_type is not None and issubclass(exc_type, sqlite3.Error)

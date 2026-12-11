#!/usr/bin/env python3
"""Durable event queue: a SQLite-backed producer-consumer log (goal 27).

The in-memory :mod:`events` bus is a UI transport (SSE fan-out); this
module adds the durable signal channel the watch machinery (goal 28+),
the scheduler-coordinator handoff (goal 32), and replay-based recovery
(goal 33) need: "this transition just happened, here is the payload",
delivered at-least-once and surviving restarts.

Storage
-------

Two tables in the board database (``data/board.db``, migration 12 of
the ``board`` schema):

* ``events_log`` — the append-only log: autoincrement ``seq`` (primary
  key, the global ordering), ``channel`` (the topic name), ``payload``
  (JSON text), ``created`` (REAL, indexed for age-based pruning).
* ``event_cursors`` — one row per consumer name with a ``last_seq``
  high-water mark.

Key decisions (documented per the goal)
---------------------------------------

* **Cursor model: per-consumer cursors.** A single global cursor would
  force every consumer to share one delivery position — the first
  consumer to advance it would blind the others. Per-consumer cursors
  (keyed by consumer name in ``event_cursors``) let independent
  consumers read the same events at their own pace; at-least-once
  delivery means a consumer that crashes before advancing its cursor
  simply re-reads the events it did not acknowledge.
* **Chat-channel events stay in-memory.** They are high-volume and
  UI-oriented; the UI already refetches full state from the API, so
  they never enter the durable log. Only the topics below are durable.
* **Pruning: age + row count, cursors reset — never stuck.** Rows
  older than ``RETENTION_DAYS`` days, and rows beyond the newest
  ``MAX_ROWS`` rows, are deleted. A consumer whose cursor falls behind
  the pruned window is *reset* to the oldest surviving ``seq`` (its
  cursor is clamped forward, never left pointing at deleted rows): the
  consumer misses the pruned history but keeps receiving everything
  from the reset point on. The log is a signal channel, not an archive.

Topic taxonomy
--------------

Durable topics (written to ``events_log`` by the retrofit sites in
:mod:`board_api`):

* ``board`` — board-scoped lifecycle events (``card_created``,
  ``card_updated``, ``card_deleted``, ``card_moved``,
  ``card_stop_requested``, ``feature_created``, ``feature_moved``,
  ``feature_updated``, ``feature_deleted``, ``feature_stop_requested``,
  ``scheduler_status``, ``coordinator_status``). The ``type`` field of
  the payload names the specific event.
* ``feature-<id>`` — one feature's pipeline events (``pipeline_event``,
  ``pipeline_run_started``, ``pipeline_run_finished``,
  ``pipeline_step_finished``, ``proposal_materialized``, ...).
* ``pipeline.finished`` — internal topic: emitted whenever a pipeline
  run finishes (the coordinator's ``pipeline_run_finished``), so the
  watch machinery can subscribe to "any pipeline finished" without
  knowing feature ids.
* ``goal.transition`` / ``feature.transition`` — internal topics for
  state transitions the watch machinery needs (goal 28+). Producers
  publish them through :func:`publish_transition`; nothing emits them
  yet beyond the retrofit sites' natural equivalents.
* ``feature.reviewable`` — the scheduler-to-coordinator handoff
  (goal 32): the coordinator's rollup hook publishes it when a
  feature's cards are all done (``running -> reviewing``); the
  pipeline consumer thread reads it and runs the review pipeline off
  the scheduler thread.
* ``pipeline.interrupted`` — crash recovery (goal 33): the
  coordinator's ``recover()`` publishes it for every stale ``running``
  pipeline run it fails at startup, so the UI/agent can see what
  happened and a re-run is one action away (the user still decides —
  the round is never auto-re-queued).

UI-only topics (in-memory bus only, never durable): the chat channels
(``<chat-id>`` with ``chat_updated`` / ``turn_error``) and the
``card-<id>`` goal-event channel (fed by the card poller from the
per-card goal databases).

Atomicity rule
--------------

A producer writes the durable row and the bus fan-out in one step:
:func:`publish` inserts the log row inside one transaction and only
then fans the event out on the in-memory bus, so a consumer never sees
a transition the log missed. If the row write fails, nothing is
published anywhere (the producer's own error handling decides whether
that is fatal).

Usage::

    import events

    seq = events.publish("board", "card_moved", {"card": card})
    for row in events.read_events("consumer-a"):
        ...
    events.ack("consumer-a", row["seq"])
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
    _sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from tools import sqlite_conn

try:
    import events as event_bus_module
except ImportError:  # running with ralphman/ itself on sys.path
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import events as event_bus_module

#: Retention: rows older than this many days are pruned.
RETENTION_DAYS = 7

#: Retention: at most this many rows are kept (the newest survive).
MAX_ROWS = 100_000

#: Internal topics for state transitions the watch machinery needs.
GOAL_TRANSITION_TOPIC = "goal.transition"
FEATURE_TRANSITION_TOPIC = "feature.transition"
PIPELINE_FINISHED_TOPIC = "pipeline.finished"

#: The scheduler-to-coordinator handoff topic (goal 32): published when
#: a feature's rollup condition is met (all cards done, feature
#: ``running -> reviewing``). The pipeline consumer thread reads it and
#: runs the review pipeline off the scheduler thread.
FEATURE_REVIEWABLE_TOPIC = "feature.reviewable"

#: The chat-classification handoff topic (goal 34): the turn worker
#: publishes it after a chat's first turn completes (cheap guards only,
#: no claim); the chat consumer thread reads it, claims the chat with
#: ``claim_classification`` and runs the one-shot title call with
#: bounded retries. Durable, so a restart mid-classification retries
#: instead of leaving the chat unclassified forever.
CHAT_CLASSIFY_TOPIC = "chat.classify"

#: The board channel name (kept in sync with board_api.BOARD_CHANNEL).
BOARD_CHANNEL = "board"

#: The feature pipeline channel prefix (board_api.FEATURE_CHANNEL_PREFIX).
FEATURE_CHANNEL_PREFIX = "feature-"

#: How often (at most) a publish triggers a prune sweep, in seconds.
PRUNE_INTERVAL_SECONDS = 300.0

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
        here = os.path.dirname(os.path.abspath(__file__))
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
                    "INSERT INTO events_log (channel, payload, created) "
                    "VALUES (?, ?, ?)",
                    (channel, row, now))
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

        Returns a list of ``{"seq", "channel", "payload", "created"}``
        dicts (``payload`` decoded from JSON), oldest first.
        """
        conn = sqlite_conn.connect(self.db_path, mode="reader",
                                   journal_mode=self.journal_mode)
        try:
            if after_seq is None:
                after_seq = self._get_cursor(conn, consumer)
            after_seq = self._clamp_cursor(conn, consumer, after_seq)
            sql = "SELECT seq, channel, payload, created FROM events_log "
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
            return [{"seq": r["seq"], "channel": r["channel"],
                     "payload": json.loads(r["payload"]),
                     "created": r["created"]} for r in rows]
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


# -- module-level default store ------------------------------------------------
#
# One EventLog per database path; the helpers below use the default
# (``paths.BOARD_DB_FILE`` when available). ``set_default_log`` lets
# tests point the helpers at a throwaway database.

_default_log: EventLog | None = None


def get_default_log() -> EventLog:
    """The process-wide default log (created lazily)."""
    global _default_log
    if _default_log is None:
        _default_log = EventLog()
    return _default_log


def set_default_log(log: EventLog | None) -> None:
    """Replace (or clear, with ``None``) the process-wide default log."""
    global _default_log
    _default_log = log


def publish(channel: str, event_type: str, payload: dict) -> int:
    """Durable publish on the default log (row + bus fan-out)."""
    return get_default_log().publish(channel, event_type, payload)


def publish_transition(topic: str, payload: dict) -> int:
    """Durable state-transition publish on the default log."""
    return get_default_log().publish_transition(topic, payload)


def read_events(consumer: str, after_seq: int = None, channel: str = None,
                limit: int = None) -> list[dict]:
    """Read events after the consumer's cursor on the default log."""
    return get_default_log().read_events(consumer, after_seq=after_seq,
                                         channel=channel, limit=limit)


def ack(consumer: str, seq: int) -> None:
    """Advance ``consumer``'s cursor on the default log."""
    get_default_log().ack(consumer, seq)


def reset_lagging_cursors() -> dict:
    """Startup cursor hygiene on the default log (goal 33)."""
    return get_default_log().reset_lagging_cursors()
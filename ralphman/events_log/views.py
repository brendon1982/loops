#!/usr/bin/env python3
"""The Events screen's read-only views and live-notify helpers.

Everything here serves the events view (durable queue + dead-letter
panels) without touching a consumer cursor:

* :func:`recent_rows` / :func:`cursors` / :func:`latest_seq` /
  :func:`oldest_seq` / :func:`list_consumers` — the read-only
  queries behind the view's paged endpoints.
* :func:`notify_payload` — the lightweight ``events``-SSE-channel
  notify frame a durable write rides (the list that changed, never
  the row payload: the client refetches on receipt).
* :func:`publish_notify` — the best-effort bus fan-out for that
  frame.
"""

from __future__ import annotations

import json
import logging
import time

try:
    from tools import sqlite_conn
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import os
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))))
    from tools import sqlite_conn

try:
    import events as event_bus_module
except ImportError:  # running with ralphman/ itself on sys.path
    import os
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    import events as event_bus_module

from .constants import BOARD_CHANNEL, EVENTS_CHANNEL

logger = logging.getLogger("ralphman.events_log")

#: Board channels ride the "board" SSE channel already: a durable row
#: written on one of them must never also fan a notify onto the events
#: channel (the events screen's queue endpoint shows the row either way).
_NON_NOTIFY_CHANNELS = (BOARD_CHANNEL,)


def notify_payload(channel: str, event_type: str, notify: dict) -> dict:
    """The lightweight ``events``-channel notify frame for a durable row.

    The frame names the events-screen list that changed (plus the
    durable ``seq``/channel/type for diagnosis) — never the row payload:
    the queue can hold a lot of data, so the client refetches from the
    paged endpoints on receipt (server authoritative). Board-channel
    rows return ``None``: their live updates already ride the ``board``
    SSE channel, so publishing them on ``events`` too would
    double-deliver.
    """
    if channel in _NON_NOTIFY_CHANNELS:
        return None
    payload = dict(notify)
    payload.setdefault("channel", channel)
    payload.setdefault("type", event_type)
    return payload


def publish_notify(channel: str, event_type: str, notify: dict,
                   bus: "event_bus_module.EventBus") -> None:
    """Fan a lightweight notify onto the ``events`` SSE channel.

    The notify names the events-screen list that changed (plus the
    durable ``seq``/channel/type for diagnosis) — never the row
    payload: the queue can hold a lot of data, so the client
    refetches from the paged endpoints on receipt (server
    authoritative). Board-channel rows are skipped: their live
    updates already ride the ``board`` channel, so publishing them
    here too would double-deliver.

    Best-effort: a failed notify is logged at debug and never
    propagates — the durable row is committed first, and the bus
    fan-out is secondary (AGENTS.md failure-logging discipline).
    """
    payload = notify_payload(channel, event_type, notify)
    if payload is None:
        return
    try:
        bus.publish(EVENTS_CHANNEL, event_type, payload)
    except Exception:
        logger.debug(
            "failed to publish %s on the %r SSE channel",
            event_type, EVENTS_CHANNEL, exc_info=True)


def recent_rows(db_path: str, limit: int = 500, channel: str = None,
                after_seq: int = None, journal_mode: str = None) -> list[dict]:
    """Recent durable-log rows, newest last (read-only).

    Same row shape as :meth:`events_log.store.EventLog.read_events`
    (``seq``, ``channel``, ``type``, decoded ``payload``, ``created``)
    but with no consumer cursor involved: ``after_seq`` filters
    directly (``None`` reads from the start of the surviving window)
    and the rows come back oldest first (newest last). ``limit`` caps
    the newest rows returned (the query orders by ``seq DESC`` and the
    result is reversed, so a small limit still returns the newest
    rows).
    """
    conn = sqlite_conn.connect(db_path, mode="reader",
                               journal_mode=journal_mode)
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


def cursors(db_path: str, journal_mode: str = None) -> dict:
    """Every consumer cursor as ``{consumer: last_seq}`` (read-only)."""
    conn = sqlite_conn.connect(db_path, mode="reader",
                               journal_mode=journal_mode)
    try:
        rows = conn.execute(
            "SELECT consumer, last_seq FROM event_cursors "
            "ORDER BY consumer").fetchall()
        return {str(r["consumer"]): int(r["last_seq"]) for r in rows}
    finally:
        conn.close()


def latest_seq(db_path: str, journal_mode: str = None) -> int:
    """The highest ``seq`` in the log (0 when empty)."""
    conn = sqlite_conn.connect(db_path, mode="reader",
                               journal_mode=journal_mode)
    try:
        row = conn.execute(
            "SELECT MAX(seq) AS m FROM events_log").fetchone()
        return int(row["m"] or 0)
    finally:
        conn.close()


def oldest_seq(db_path: str, journal_mode: str = None) -> int:
    """The lowest surviving ``seq`` in the log (0 when empty)."""
    conn = sqlite_conn.connect(db_path, mode="reader",
                               journal_mode=journal_mode)
    try:
        row = conn.execute(
            "SELECT MIN(seq) AS m FROM events_log").fetchone()
        return int(row["m"]) if row and row["m"] is not None else 0
    finally:
        conn.close()


def list_consumers(db_path: str, journal_mode: str = None) -> list[str]:
    """Every consumer name with a cursor row, sorted."""
    conn = sqlite_conn.connect(db_path, mode="reader",
                               journal_mode=journal_mode)
    try:
        rows = conn.execute(
            "SELECT consumer FROM event_cursors ORDER BY consumer").fetchall()
        return [str(r["consumer"]) for r in rows]
    finally:
        conn.close()


__all__ = [
    "notify_payload",
    "publish_notify",
    "recent_rows",
    "cursors",
    "latest_seq",
    "oldest_seq",
    "list_consumers",
]

#!/usr/bin/env python3
"""Read-only HTTP endpoints for the durable events queue.

Serves the two GET endpoints the Events screen consumes:

* ``GET /api/events/queue`` — recent ``events_log`` rows (newest last)
  plus the consumer cursors from ``event_cursors``.
* ``GET /api/events/dead-letter`` — the parked ``dead_letter`` rows
  (the store). When the store is absent (no ``dead_letter``
  table — an un-migrated database) the endpoint degrades gracefully
  with ``{"rows": [], "available": false}`` instead of failing.

Plain request/response JSON by design: these endpoints are the
refetch source of truth for the Events screen's live updates. The
server's ``events`` SSE channel carries only a lightweight notify
signal (``queue_event`` / ``dead_letter_event`` — which list changed,
never the row); on receipt the client refetches the named list from
here. Read-only: nothing here publishes, acks, or otherwise changes
consumer behaviour.
"""

from __future__ import annotations

import logging
import sqlite3

import ralphman.events_log as events_log
from ralphman.board_api._common import _query_params

logger = logging.getLogger("ralphman.events_api")

#: Default and hard-cap row counts for both endpoints.
DEFAULT_LIMIT = 500
MAX_LIMIT = 2000


def _int_param(params: dict, name: str, default: int) -> int:
    """Parse an integer query param; raises ``ValueError`` on garbage."""
    if name not in params:
        return default
    return int(params[name])


def _limit_param(params: dict) -> int:
    """The ``limit`` query param, clamped to ``[1, MAX_LIMIT]``."""
    limit = _int_param(params, "limit", DEFAULT_LIMIT)
    return max(1, min(limit, MAX_LIMIT))


def handle_events_get(handler, path: str, parsed) -> None:
    """Route ``/api/events/queue`` and ``/api/events/dead-letter``."""
    if path == "/api/events/queue":
        return queue_view(handler, parsed)
    if path == "/api/events/dead-letter":
        return dead_letter_view(handler, parsed)
    return handler._send_error_json("Not found", 404)


def queue_view(handler, parsed) -> None:
    """``GET /api/events/queue`` — recent rows + consumer cursors."""
    params = _query_params(parsed.query)
    try:
        limit = _limit_param(params)
        after_seq = _int_param(params, "after_seq", None)
    except ValueError:
        return handler._send_error_json(
            "limit and after_seq must be integers.", 400)
    if after_seq is not None and after_seq < 0:
        return handler._send_error_json("after_seq must be >= 0.", 400)
    channel = params.get("channel")
    log = events_log.get_default_log()
    try:
        rows = log.recent_rows(limit=limit, channel=channel,
                               after_seq=after_seq)
        cursors = log.cursors()
    except sqlite3.Error as exc:
        # A missing/unmigrated database must not 500 the screen: log
        # the failure and degrade to empty views.
        logger.warning("events queue read failed: %s", exc, exc_info=True)
        rows, cursors = [], {}
    return handler._send_json({"rows": rows, "cursors": cursors})


def dead_letter_view(handler, parsed) -> None:
    """``GET /api/events/dead-letter`` — parked rows, graceful degrade."""
    params = _query_params(parsed.query)
    try:
        limit = _limit_param(params)
    except ValueError:
        return handler._send_error_json("limit must be an integer.", 400)
    log = events_log.get_default_log()
    try:
        rows = log.dead_letters()[-limit:]
    except sqlite3.OperationalError as exc:
        # No ``dead_letter`` table (the store absent): the screen
        # degrades gracefully instead of failing.
        logger.debug("dead-letter store unavailable: %s", exc,
                     exc_info=True)
        return handler._send_json(
            {"rows": [], "available": False,
             "note": "dead-letter store not available"})
    except sqlite3.Error as exc:
        logger.warning("dead-letter read failed: %s", exc, exc_info=True)
        return handler._send_json(
            {"rows": [], "available": False,
             "note": "dead-letter store read failed"})
    return handler._send_json({"rows": rows, "available": True})

"""Shared helpers for the insight board tools.

Read-only connection helpers, argument validators, and the constants
shared across the history/events/stats modules.
"""

from __future__ import annotations

import sqlite3

from tools import sqlite_conn

#: Default and maximum number of history rows returned per call.
DEFAULT_HISTORY_LIMIT = 50
MAX_HISTORY_LIMIT = 200

#: Default and maximum number of events returned per call.
DEFAULT_EVENTS_LIMIT = 100
MAX_EVENTS_LIMIT = 500

#: Payloads longer than this are truncated with an explicit marker.
MAX_PAYLOAD_CHARS = 400

#: One day in seconds (for the ``since_days`` window and backlog age).
DAY_SECONDS = 86400.0


def _connect_readonly(path: str) -> sqlite3.Connection:
    """Open ``path`` strictly read-only (writes fail at the connection).

    The factory builds the ``file:...?mode=ro`` URI (correct Windows
    path escaping) and opens with ``uri=True``.
    """
    return sqlite_conn.connect(path, mode="readonly")


def _board_connection(store):
    """A read-only connection to the board catalogue database."""
    return _connect_readonly(store.board_path)


def _non_negative_int(value, name: str):
    """Validate an optional non-negative int argument; (value, error)."""
    if value is None:
        return None, None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None, f"error: {name} must be an integer"
    if number < 0:
        return None, f"error: {name} must not be negative"
    return number, None


def _bounded_int(value, name: str, default: int, maximum: int):
    """Validate an optional limit argument; (value, error)."""
    number, error = _non_negative_int(value, name)
    if error:
        return None, error
    if number is None:
        return default, None
    if number == 0:
        return 0, None
    return min(number, maximum), None

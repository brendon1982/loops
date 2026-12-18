#!/usr/bin/env python3
"""Shared constants, field tuples, and helpers for the board package.

Every module in :mod:`ralphman.board` imports from here; nothing in this
module depends on the rest of the package.
"""

from __future__ import annotations

import logging
import os
import sqlite3

try:
    from tools import sqlite_conn
except ImportError:  # running with ralphman/ itself on sys.path (server)
    # The workspace root is not on sys.path in server mode; add it so
    # ``tools`` (which must stay importable without ralphman/) resolves.
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from tools import sqlite_conn

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
BOARD_DB = os.path.join(DATA_DIR, "board.db")

#: The five allowed columns, in board order.
COLUMNS = ("backlog", "todo", "wip", "done", "failed")

#: The allowed movement reasons recorded in card_history. "agent" is
#: the move endpoint's reason (agent tool calls move goals through
#: this endpoint); "user" is reserved for genuinely human-originated
#: moves made directly through the store.
REASONS = ("create", "user", "agent", "scheduler", "recovery", "stop")

#: The allowed card-link kinds recorded in card_links.
LINK_KINDS = ("depends_on", "related_to", "blocks")

#: The allowed feature statuses recorded in features.status.
FEATURE_STATUSES = ("draft", "running", "complete", "attention")

#: Statuses retired from FEATURE_STATUSES that existing databases may
#: still hold until the coordinator's startup remap rewrites them.
#: No code path produces them; they are recognised only so recovery
#: can read and rewrite stranded rows (see
#: ``Coordinator.recover``).
LEGACY_FEATURE_STATUSES = ("reviewing",)

#: The allowed feature history reasons recorded in card_history for
#: feature rows (the feature id in ``card_id``).
FEATURE_REASONS = ("create", "status", "attention_set", "attention_cleared")

_CARD_FIELDS = (
    "id", "title", "description", "column", "position",
    "workspace", "instance", "goal_db", "feature_id",
    "created", "updated", "started_at", "finished_at",
    "exit_status", "error",
)

_HISTORY_FIELDS = (
    "id", "card_id", "from_column", "to_column",
    "reason", "exit_status", "error", "created",
)

_FEATURE_FIELDS = (
    "id", "title", "description", "status", "position",
    "needs_attention", "worktree_path", "branch", "base_sha",
    "created", "updated",
)


def _read_goal_row(goal_db) -> tuple | None:
    """Return the goal row's (title, body) or None when unavailable.

    Used by the search-index rebuild/refresh paths: a missing goal
    database file or a missing goal row simply contributes no ``goal``
    index row.
    """
    if not goal_db or not os.path.isfile(goal_db):
        return None
    try:
        with sqlite_conn.connection(goal_db, mode="reader") as conn:
            row = conn.execute(
                "SELECT title, body FROM goal WHERE id = 1").fetchone()
    except sqlite3.Error:
        return None
    return tuple(row) if row is not None else None


def _normalise_tag_names(names) -> list[str]:
    """Normalise tag names: trim, lowercase, drop empties, dedupe.

    A single string is treated as one name; an iterable of strings is
    normalised element-wise. The result keeps first-seen order.
    """
    if names is None:
        return []
    if isinstance(names, str):
        names = [names]
    seen: dict = {}
    for name in names:
        normalised = str(name or "").strip().lower()
        if normalised and normalised not in seen:
            seen[normalised] = None
    return list(seen)


def goal_db_path(card_id: str, directory: str = None) -> str:
    """Return the per-goal database path for a card id.

    Per-goal databases live in a ``goals`` subfolder of the data folder.
    """
    directory = directory or os.path.join(DATA_DIR, "goals")
    return os.path.join(directory, "goal-%s.db" % card_id)


_logger = logging.getLogger("ralphman.board")


def publish_created(event_type: str, payload: dict, chat_id: str = None) -> None:
    """Publish a durable board-channel creation event (store-side).

    The board store is the single publisher of ``card_created`` /
    ``feature_created`` events: the row is committed before the publish,
    and ``events_log.publish`` writes the durable row and fans the event
    out on the process-wide in-memory bus in one step (no second
    fan-out). ``chatId`` is added to the payload when ``chat_id`` is
    given; the ``type`` stamp is added otherwise (the shape the watch
    dispatcher matches on).

    The events module is imported defensively: the board package must
    stay importable and functional even if it is broken — a failed
    publish degrades to a debug log record, never an exception.
    """
    stamped = dict(payload or {})
    stamped.setdefault("type", event_type)
    if chat_id is not None:
        stamped["chatId"] = chat_id
    try:
        try:
            import events_log
        except ImportError:
            from ralphman import events_log
        events_log.publish("board", event_type, stamped)
    except Exception:  # noqa: BLE001 - publishing is best-effort
        # Creation still succeeded; the durable publish failed, so log
        # at debug (findable, not noisy) instead of swallowing silently.
        _logger.debug("board store: %s publish failed", event_type,
                      exc_info=True)


class CardNotFoundError(Exception):
    """Raised when a card id does not exist in the catalogue."""


class FeatureNotFoundError(Exception):
    """Raised when a feature id does not exist in the catalogue."""

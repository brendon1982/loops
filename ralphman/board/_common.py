#!/usr/bin/env python3
"""Shared constants, field tuples, and helpers for the board package.

Every module in :mod:`ralphman.board` imports from here; nothing in this
module depends on the rest of the package.
"""

from __future__ import annotations

import logging
import os
import sqlite3
import sys

try:
    from tools import sqlite_conn
except ImportError:  # running with ralphman/ itself on sys.path (server)
    # The workspace root is not on sys.path in server mode; add it so
    # ``tools`` (which must stay importable without ralphman/) resolves.
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from tools import sqlite_conn

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
BOARD_DB = os.path.join(DATA_DIR, "board.db")

#: ``paths`` module objects whose ``DATA_DIR`` the canonical goal-DB
#: locations follow, in preference order. Bare and package-qualified
#: ``paths`` are distinct module objects with separate ``DATA_DIR``
#: globals (server mode vs. ralphman/-on-sys.path mode); whichever the
#: process actually configured wins (see :func:`goal_db_path`).
_DATA_DIR_CANDIDATES = ("paths", "ralphman.paths")

#: The five allowed columns, in board order.
COLUMNS = ("backlog", "todo", "wip", "done", "failed")

#: The allowed movement reasons recorded in card_history. "agent" is
#: the move endpoint's reason (agent tool calls move goals through
#: this endpoint); "user" is reserved for genuinely human-originated
#: moves made directly through the store.
REASONS = ("create", "user", "agent", "scheduler", "recovery", "stop")

#: The allowed link kinds recorded in card_links and feature_links.
#: ``depends_on`` is the sole sequencing/gating edge; ``related_to``
#: is an undirected association. (``blocks`` was retired: nothing ever
#: consumed it for behaviour; the schema migrations purge existing
#: rows.)
LINK_KINDS = ("depends_on", "related_to")

#: The allowed feature statuses recorded in features.status.
#: ``archived`` is the archive state: an archived feature disappears
#: from the board columns and is reachable only through the paged
#: archived listing (:meth:`BoardStore.list_archived_features`).
FEATURE_STATUSES = ("draft", "running", "complete", "attention",
                    "archived")

#: Statuses retired from FEATURE_STATUSES that existing databases may
#: still hold until the coordinator's startup remap rewrites them.
#: No code path produces them; they are recognised only so recovery
#: can read and rewrite stranded rows (see
#: ``Coordinator.recover``).
LEGACY_FEATURE_STATUSES = ("reviewing",)

#: The allowed feature history reasons recorded in card_history for
#: feature rows (the feature id in ``card_id``). ``worktree_created``
#: rows carry the creation detail (branch + worktree path) as JSON in
#: ``detail`` — one row per successful creation episode.
FEATURE_REASONS = ("create", "status", "attention_set",
                   "attention_cleared", "worktree_created")

_CARD_FIELDS = (
    "id", "title", "description", "column", "position",
    "workspace", "instance", "goal_db", "feature_id",
    "created", "updated", "started_at", "finished_at",
    "exit_status", "error",
)

_HISTORY_FIELDS = (
    "id", "card_id", "from_column", "to_column",
    "reason", "exit_status", "error", "created", "detail",
)

_FEATURE_FIELDS = (
    "id", "title", "description", "status", "position",
    "needs_attention", "worktree_path", "branch", "base_sha",
    "created", "updated",
)

_logger = logging.getLogger("ralphman.board")


def resolve_goal_db(goal_db, card_id: str = None) -> str | None:
    """Resolve a stored ``cards.goal_db`` hint to a live goal database path.

    The canonical location of a goal database is derivable from the card
    id (``goals/goal-<card_id>.db`` under the current data dir), so the
    stored column is a hint, not the authority: when the hint no longer
    exists but the canonical path does (the data directory moved with
    its files), the canonical path wins and a debug record notes the
    mismatch. Returns the resolved path, or ``None`` when there is no
    hint and no canonical guess (no card id). Callers keep their own
    file-existence checks for the "no goal DB" case.
    """
    derived = goal_db_path(card_id) if card_id else None
    if goal_db and not os.path.isfile(goal_db):
        if derived and os.path.isfile(derived):
            _logger.debug(
                "goal db hint %r stale; resolved to canonical %r "
                "(data dir relocated?)", goal_db, derived)
            return derived
    return goal_db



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
    The data folder is resolved through ``paths.DATA_DIR`` at call time,
    so a relocated data directory (``paths.configure(data_dir=...)``)
    moves the canonical goal-DB locations with it; the ``DATA_DIR``
    constant pinned at import time is only a fallback.
    """
    if directory is None:
        # Pick whichever ``paths`` module object is already imported in
        # this process (they are distinct copies in server mode: bare
        # vs. package-qualified); ``configure(data_dir=...)`` may have
        # been applied to either. ``_DATA_DIR_CANDIDATES`` preserves
        # that preference order; the import-failure fallback constant is
        # only the last resort.
        for module_name in _DATA_DIR_CANDIDATES:
            module = sys.modules.get(module_name)
            if module is not None and getattr(module, "DATA_DIR", None):
                directory = os.path.join(module.DATA_DIR, "goals")
                break
        else:
            directory = os.path.join(DATA_DIR, "goals")
    return os.path.join(directory, "goal-%s.db" % card_id)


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

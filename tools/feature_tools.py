"""The six feature tools: create, list, read, update, delete, stop.

Features are the feature-level work entities: each feature
groups goals (``cards.feature_id``) and moves through the feature
statuses ``draft`` / ``running`` / ``complete`` / ``attention``. The
chat bot is the only creator of features and goals (manual UI
creation is removed).

Each tool is a pure function taking a ``BoardStore`` (obtained via
:func:`tools.board_support.get_board_store`) plus its arguments, and
returning a model-visible result string. Errors are always ``error: ...``
strings; no exception escapes a tool.

Registration
------------

The ``TOOL_SPEC``s are appended to the chat registry's ``TOOLS`` list
(``tools/chat_registry.py``); dispatch and labelling live in
``tools/core.py``. Feature tools are chat-only and never registered for
the loops.
"""

from __future__ import annotations

import time

from tools.feature_stop_support import stop_feature_loop

#: The allowed feature statuses (mirrors ralphman.board.FEATURE_STATUSES).
FEATURE_STATUSES = ("draft", "running", "complete", "attention")

#: Default and maximum number of features feature_list returns.
DEFAULT_LIST_LIMIT = 50
MAX_LIST_LIMIT = 200

#: Default and maximum number of history rows feature_read returns.
DEFAULT_HISTORY_LIMIT = 10
MAX_HISTORY_LIMIT = 50

TOOL_NAME_CREATE = "feature_create"
TOOL_NAME_LIST = "feature_list"
TOOL_NAME_READ = "feature_read"
TOOL_NAME_UPDATE = "feature_update"
TOOL_NAME_DELETE = "feature_delete"
TOOL_NAME_STOP = "feature_stop"


# -- specs -------------------------------------------------------------------

TOOL_SPEC_CREATE = {
    "type": "function",
    "function": {
        "name": TOOL_NAME_CREATE,
        "description": (
            "Create a feature (a feature-level work entity that groups "
            "goals). New features start in 'draft' unless a status "
            "is given; use 'todo'-style intent by creating the feature "
            "and its goals with goal_create(feature_id=...)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "Feature title (required).",
                },
                "description": {
                    "type": "string",
                    "description": "Feature description.",
                },
                "status": {
                    "type": "string",
                    "enum": list(FEATURE_STATUSES),
                    "description": (
                        "Starting status (default: draft). Use 'running' "
                        "when the bot is told to start work on it."
                    ),
                },
            },
            "required": ["title"],
            "additionalProperties": False,
        },
    },
}

TOOL_SPEC_LIST = {
    "type": "function",
    "function": {
        "name": TOOL_NAME_LIST,
        "description": (
            "List features grouped by status in board order. Optionally "
            "filter by status and cap the number of features returned. "
            "Feature titles/descriptions are searchable via board_search."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "enum": list(FEATURE_STATUSES),
                    "description": "Only list features in this status.",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of features to return.",
                },
            },
            "additionalProperties": False,
        },
    },
}

TOOL_SPEC_READ = {
    "type": "function",
    "function": {
        "name": TOOL_NAME_READ,
        "description": (
            "Read one feature in full: its record, its goals "
            "(titles, columns, statuses), and its most recent status "
            "history rows."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "feature_id": {
                    "type": "string",
                    "description": "The feature id (required).",
                },
                "history_limit": {
                    "type": "integer",
                    "description": "Number of recent history rows to return.",
                },
            },
            "required": ["feature_id"],
            "additionalProperties": False,
        },
    },
}

TOOL_SPEC_UPDATE = {
    "type": "function",
    "function": {
        "name": TOOL_NAME_UPDATE,
        "description": (
            "Edit a feature's title, description, or status. A status "
            "change is recorded in the feature history."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "feature_id": {
                    "type": "string",
                    "description": "The feature id.",
                },
                "title": {
                    "type": "string",
                    "description": "New feature title.",
                },
                "description": {
                    "type": "string",
                    "description": "New feature description.",
                },
                "status": {
                    "type": "string",
                    "enum": list(FEATURE_STATUSES),
                    "description": "New feature status.",
                },
            },
            "required": ["feature_id"],
            "additionalProperties": False,
        },
    },
}

TOOL_SPEC_DELETE = {
    "type": "function",
    "function": {
        "name": TOOL_NAME_DELETE,
        "description": (
            "Delete a feature. Its goals that are not in 'done' are "
            "deleted with it (cascade); done goals are kept. The feature's "
            "status history rows survive (the log is append-only)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "feature_id": {
                    "type": "string",
                    "description": "The feature id.",
                },
            },
            "required": ["feature_id"],
            "additionalProperties": False,
        },
    },
}

TOOL_SPEC_STOP = {
    "type": "function",
    "function": {
        "name": TOOL_NAME_STOP,
        "description": (
            "Stop the running loop for a feature. The scheduler keeps "
            "running and picks the next queued goal once the loop "
            "observes the cancellation; the feature becomes movable "
            "again after the stop lands. Only a feature whose goal "
            "loop is currently running can be stopped."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "feature_id": {
                    "type": "string",
                    "description": "The feature id.",
                },
            },
            "required": ["feature_id"],
            "additionalProperties": False,
        },
    },
}

#: The six feature tool specs, in tool order.
FEATURE_TOOL_SPECS = [
    TOOL_SPEC_CREATE,
    TOOL_SPEC_LIST,
    TOOL_SPEC_READ,
    TOOL_SPEC_UPDATE,
    TOOL_SPEC_DELETE,
    TOOL_SPEC_STOP,
]


# -- formatting helpers --------------------------------------------------------

def _fmt_time(value) -> str:
    """Format a unix timestamp as UTC ISO text (empty when absent)."""
    if value is None:
        return ""
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(float(value)))
    except (ValueError, OSError):
        return str(value)


def _fmt_feature_line(feature: dict) -> str:
    """One feature as a compact single line for feature_list output."""
    return "  - id=%s title=%r status=%s position=%g needs_attention=%s" % (
        feature["id"], feature["title"], feature["status"],
        feature["position"],
        "yes" if feature.get("needs_attention") else "no")


def _fmt_feature_record(feature: dict) -> str:
    """The full feature record, one field per line.

    Path-bearing fields (``worktree_path``) are deliberately omitted:
    tool results must never expose filesystem paths.
    """
    lines = []
    for key in ("id", "title", "description", "status", "position",
                "needs_attention", "created", "updated"):
        value = feature.get(key)
        if key in ("created", "updated"):
            value = _fmt_time(value)
        lines.append("  %s: %s" % (key, "" if value is None else value))
    return "\n".join(lines)


def _fmt_card_rows(cards: list[dict]) -> str:
    """The feature's goals as compact lines (board order)."""
    if not cards:
        return "  (no goals)"
    return "\n".join(
        "  - id=%s column=%s title=%r" % (
            card["id"], card["column"], card["title"])
        for card in cards)


def _fmt_history_rows(rows: list[dict]) -> str:
    """Feature status history rows as compact lines (oldest first)."""
    if not rows:
        return "  (no history)"
    return "\n".join(
        "  - %s -> %s reason=%s at=%s" % (
            row.get("from_column") or "(new)",
            row.get("to_column"),
            row.get("reason"),
            _fmt_time(row.get("created")),
        )
        for row in rows)


def _error(exc: Exception) -> str:
    return "error: %s: %s" % (type(exc).__name__, exc)


def _positive_int(value, name: str, maximum: int):
    """Validate an optional positive int argument; returns (value, error)."""
    if value is None:
        return None, None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None, f"error: {name} must be an integer"
    if number < 1:
        return None, f"error: {name} must be at least 1"
    if number > maximum:
        number = maximum
    return number, None


# -- the tools ------------------------------------------------------------------

def feature_create(store, title: str, description: str = None,
                   status: str = None, chat_id: str = None) -> str:
    """Create a feature (default status 'draft').

    ``chat_id`` is the id of the chat the feature was created from (the
    dispatch layer supplies it; it is never a model-visible parameter).
    It is forwarded to the store, which stamps it onto the durable
    ``feature_created`` event; ``None`` publishes without ``chatId``.
    """
    title = str(title or "").strip()
    if not title:
        return "error: title must not be empty"
    status = str(status).strip() if status else None
    if status is not None and status not in FEATURE_STATUSES:
        return (f"error: invalid status {status!r} "
                f"(allowed: {', '.join(FEATURE_STATUSES)})")
    try:
        feature = store.create_feature(title, description=description or "",
                                       chat_id=chat_id,
                                       **({"status": status} if status else {}))
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)
    return "created feature:\n" + _fmt_feature_record(feature)


def feature_list(store, status: str = None, limit: int = None) -> str:
    """List features grouped by status in board order."""
    status = str(status).strip() if status else None
    if status is not None and status not in FEATURE_STATUSES:
        return (f"error: invalid status {status!r} "
                f"(allowed: {', '.join(FEATURE_STATUSES)})")
    limit, error = _positive_int(limit, "limit", MAX_LIST_LIMIT)
    if error:
        return error
    if limit is None:
        limit = DEFAULT_LIST_LIMIT
    try:
        features = store.list_features()
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)
    if status:
        features = [f for f in features if f["status"] == status]
    total = len(features)
    shown = features[:limit]
    grouped: dict = {}
    for feature in shown:
        grouped.setdefault(feature["status"], []).append(feature)
    lines = []
    for name in FEATURE_STATUSES:
        if status and name != status:
            continue
        group = grouped.get(name, [])
        lines.append("%s (%d):" % (name, len(group)))
        lines.extend(_fmt_feature_line(f) for f in group)
    if total > len(shown):
        lines.append(f"... {total - len(shown)} more feature(s) not shown "
                     f"(limit={limit})")
    return "\n".join(lines)


def feature_read(store, feature_id: str, history_limit: int = None) -> str:
    """Full detail for one feature: record + goals + recent history."""
    feature_id = str(feature_id or "").strip()
    if not feature_id:
        return "error: feature_id is required"
    history_limit, error = _positive_int(history_limit, "history_limit",
                                         MAX_HISTORY_LIMIT)
    if error:
        return error
    if history_limit is None:
        history_limit = DEFAULT_HISTORY_LIMIT
    try:
        feature = store.get_feature(feature_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)
    try:
        cards = store.cards_for_feature(feature_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)
    try:
        history = store.feature_history(feature_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)
    recent = history[-history_limit:]
    lines = ["feature:", _fmt_feature_record(feature), "", "goals:"]
    lines.append(_fmt_card_rows(cards))
    lines.append("")
    lines.append("history (most recent %d of %d, oldest first):"
                 % (len(recent), len(history)))
    lines.append(_fmt_history_rows(recent))
    return "\n".join(lines)


def feature_update(store, feature_id: str, title: str = None,
                   description: str = None, status: str = None) -> str:
    """Edit a feature's title, description, or status."""
    feature_id = str(feature_id or "").strip()
    if not feature_id:
        return "error: feature_id is required"
    if status is not None:
        status = str(status).strip()
        if status not in FEATURE_STATUSES:
            return (f"error: invalid status {status!r} "
                    f"(allowed: {', '.join(FEATURE_STATUSES)})")
    if title is None and description is None and status is None:
        return "error: nothing to update (provide title, description, " \
               "or status)"
    try:
        feature = store.update_feature(feature_id, title=title,
                                       description=description,
                                       status=status)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)
    return "updated feature:\n" + _fmt_feature_record(feature)


def feature_delete(store, feature_id: str) -> str:
    """Delete a feature; non-done goals cascade, history survives."""
    feature_id = str(feature_id or "").strip()
    if not feature_id:
        return "error: feature_id is required"
    try:
        feature = store.get_feature(feature_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)
    try:
        store.delete_feature(feature_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)
    return (f"deleted feature {feature_id} ({feature['title']!r}); "
            f"non-done goals were deleted with it; feature history "
            f"rows survive")


def _resolve_scheduler():
    """Return the in-server scheduler, or None when none exists.

    The scheduler is a module-level slot on ``ralphman.paths`` (built
    lazily by the server); reading the slot never constructs one, so a
    standalone workspace simply gets ``None``. The import is defensive:
    a missing/broken ``ralphman`` package degrades to ``None`` (the
    guards then report "Scheduler is not running.").
    """
    try:
        from ralphman import paths
        return paths.scheduler
    except Exception:  # noqa: BLE001 — degrade to "no scheduler"
        return None


def feature_stop(store, feature_id: str, scheduler=None) -> str:
    """Stop the feature's running goal loop (the scheduler keeps running).

    ``scheduler`` is the injected scheduler boundary (duck-typed:
    ``is_running`` / ``current_card_id`` / ``stop_current()``); when
    omitted it is resolved from ``ralphman.paths``. The guard sequence
    is shared with the board API's stop endpoint through
    ``tools/feature_stop_support.py`` so both surfaces stay in sync.
    """
    feature_id = str(feature_id or "").strip()
    if not feature_id:
        return "error: feature_id is required"
    if scheduler is None:
        scheduler = _resolve_scheduler()
    try:
        ok, message = stop_feature_loop(store, feature_id, scheduler)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)
    if not ok:
        return "error: %s" % message
    try:
        feature = store.get_feature(feature_id)
        title = feature["title"]
    except Exception as exc:  # noqa: BLE001 — the stop already happened
        return ("Loop stop requested for feature %s (title unavailable: "
                "%s)" % (feature_id, exc))
    return "Loop stop requested for feature %s (%r); the scheduler keeps " \
           "running and will pick the next queued goal." % (feature_id, title)

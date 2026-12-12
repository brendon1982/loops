"""The six core goal tools: list, read, create, update, delete, move.

Each tool is a pure function taking a ``BoardStore`` (obtained via
:func:`tools.board_support.get_board_store`) plus its arguments, and
returning a model-visible result string. Errors are always ``error: ...``
strings; no exception escapes a tool.

The tools talk to the Kanban catalogue through
:class:`ralphman.board.BoardStore` and to each goal's goal text
(``goal`` table: title/body/prompt) through plain stdlib ``sqlite3`` —
the same layout ``ralphman/board_api.py`` uses.

Registration
------------

The ``TOOL_SPEC``s are appended to the chat registry's ``TOOLS`` list
(``tools/chat_registry.py``); dispatch and labelling live in
``tools/core.py``. Goal tools are chat-only and never registered for
the loops.
"""

from __future__ import annotations

import os
import sqlite3
import time

from tools import sqlite_conn
from tools.board_support import get_board_store

TOOL_NAME_LIST = "goal_list"
TOOL_NAME_READ = "goal_read"
TOOL_NAME_CREATE = "goal_create"
TOOL_NAME_UPDATE = "goal_update"
TOOL_NAME_DELETE = "goal_delete"
TOOL_NAME_MOVE = "goal_move"

#: The five allowed columns, in board order (mirrors ralphman.board.COLUMNS).
COLUMNS = ("backlog", "todo", "wip", "done", "failed")

#: Only backlog goals are editable.
EDITABLE_COLUMN = "backlog"

#: Default and maximum number of goals goal_list returns.
DEFAULT_LIST_LIMIT = 50
MAX_LIST_LIMIT = 200

#: Default and maximum number of history rows goal_read returns.
DEFAULT_HISTORY_LIMIT = 10
MAX_HISTORY_LIMIT = 50

#: The goal row id in every per-goal goal database (board_api convention).
GOAL_ROW_ID = 1


# -- specs -------------------------------------------------------------------

TOOL_SPEC_LIST = {
    "type": "function",
    "function": {
        "name": TOOL_NAME_LIST,
        "description": (
            "List goals, grouped by column in board order. Goals are "
            "the children of features (see feature_list for the "
            "feature-level view). Optionally filter by column, a "
            "case-insensitive title substring, and/or a tag, and cap "
            "the number of goals returned. Feature "
            "titles/descriptions are searchable via board_search "
            "(FTS5)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "column": {
                    "type": "string",
                    "enum": list(COLUMNS),
                    "description": "Only list goals in this column.",
                },
                "search": {
                    "type": "string",
                    "description": "Case-insensitive substring of the title.",
                },
                "tag": {
                    "type": "string",
                    "description": (
                        "Only list goals carrying this tag (names are "
                        "normalised: trimmed, lowercased)."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of goals to return.",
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
            "Read one goal in full: its record, its goal text "
            "(title/body/prompt), its parent feature, and its most "
            "recent history rows. Identify the goal by goal_id, or by "
            "a unique title."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "goal_id": {
                    "type": "string",
                    "description": "The goal id.",
                },
                "title": {
                    "type": "string",
                    "description": (
                        "Goal title for a unique-title lookup (used "
                        "when goal_id is not given)."
                    ),
                },
                "history_limit": {
                    "type": "integer",
                    "description": "Number of recent history rows to return.",
                },
            },
            "additionalProperties": False,
        },
    },
}

TOOL_SPEC_CREATE = {
    "type": "function",
    "function": {
        "name": TOOL_NAME_CREATE,
        "description": (
            "Create a goal. Goals in the todo column are queued for "
            "the scheduler immediately; backlog goals wait. Pass "
            "feature_id to make the goal a child of an existing "
            "feature — this is how you decompose a feature into goals. "
            "Goals without a feature_id are plain board cards and are "
            "always eligible for scheduling."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "Goal title (required).",
                },
                "description": {
                    "type": "string",
                    "description": "Short goal description.",
                },
                "goal_title": {
                    "type": "string",
                    "description": "Goal title (defaults to the goal title).",
                },
                "body": {
                    "type": "string",
                    "description": "Goal body text.",
                },
                "prompt": {
                    "type": "string",
                    "description": "Goal prompt text.",
                },
                "column": {
                    "type": "string",
                    "enum": list(COLUMNS),
                    "description": "Starting column (default: backlog).",
                },
                "workspace": {
                    "type": "string",
                    "description": "Workspace the goal belongs to.",
                },
                "instance": {
                    "type": "string",
                    "description": "Loop instance the goal belongs to.",
                },
                "position": {
                    "type": "number",
                    "description": "Insert slot within the column.",
                },
                "feature_id": {
                    "type": "string",
                    "description": (
                        "Make the new goal a child of this feature (the "
                        "feature must exist). Use it to decompose a "
                        "feature into goals in the same call."
                    ),
                },
            },
            "required": ["title"],
            "additionalProperties": False,
        },
    },
}

TOOL_SPEC_UPDATE = {
    "type": "function",
    "function": {
        "name": TOOL_NAME_UPDATE,
        "description": (
            "Edit a goal's title, description, or goal text. Only "
            "goals in the backlog column are editable."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "goal_id": {
                    "type": "string",
                    "description": "The goal id.",
                },
                "title": {
                    "type": "string",
                    "description": "New goal title.",
                },
                "description": {
                    "type": "string",
                    "description": "New goal description.",
                },
                "goal_title": {
                    "type": "string",
                    "description": "New goal title.",
                },
                "body": {
                    "type": "string",
                    "description": "New goal body text.",
                },
                "prompt": {
                    "type": "string",
                    "description": "New goal prompt text.",
                },
            },
            "required": ["goal_id"],
            "additionalProperties": False,
        },
    },
}

TOOL_SPEC_DELETE = {
    "type": "function",
    "function": {
        "name": TOOL_NAME_DELETE,
        "description": (
            "Delete a goal. The goal's movement history rows survive "
            "(the log is append-only). Note: deleting a feature "
            "cascades to its non-done goals — use feature_delete for "
            "that."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "goal_id": {
                    "type": "string",
                    "description": "The goal id.",
                },
            },
            "required": ["goal_id"],
            "additionalProperties": False,
        },
    },
}

TOOL_SPEC_MOVE = {
    "type": "function",
    "function": {
        "name": TOOL_NAME_MOVE,
        "description": (
            "Move a goal to another column (e.g. move a failed goal "
            "back to todo to retry it), or reorder it within its "
            "current column. Most goal transitions (todo -> wip -> "
            "done/failed) are driven by the scheduler automatically. "
            "The movement is recorded in the goal history with reason "
            "'user'."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "goal_id": {
                    "type": "string",
                    "description": "The goal id.",
                },
                "column": {
                    "type": "string",
                    "enum": list(COLUMNS),
                    "description": "Target column.",
                },
                "position": {
                    "type": "number",
                    "description": "Insert slot within the target column.",
                },
            },
            "required": ["goal_id", "column"],
            "additionalProperties": False,
        },
    },
}

#: The six core goal tool specs, in board order.
GOAL_CORE_TOOL_SPECS = [
    TOOL_SPEC_LIST,
    TOOL_SPEC_READ,
    TOOL_SPEC_CREATE,
    TOOL_SPEC_UPDATE,
    TOOL_SPEC_DELETE,
    TOOL_SPEC_MOVE,
]


# -- goal database helpers (stdlib sqlite3, board_api layout) -----------------

def _connect_goal_db(path: str) -> sqlite3.Connection:
    # WAL + synchronous=NORMAL (set by the factory); journal_mode is a
    # durable property of the database file, so this is a cheap no-op
    # once the goal DB has been switched to WAL.
    return sqlite_conn.connect(path)


def read_goal_text(goal_db: str) -> dict:
    """Return the goal row as {title, body, prompt} (empty when absent)."""
    if not goal_db or not os.path.isfile(goal_db):
        return {"title": "", "body": "", "prompt": ""}
    conn = _connect_goal_db(goal_db)
    try:
        row = conn.execute(
            "SELECT title, body, prompt FROM goal WHERE id = ?",
            (GOAL_ROW_ID,),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return {"title": "", "body": "", "prompt": ""}
    return {"title": row["title"], "body": row["body"],
            "prompt": row["prompt"]}


def write_goal_text(goal_db: str, title: str, body: str, prompt: str) -> None:
    """Write the goal row (INSERT OR REPLACE at the fixed row id)."""
    conn = _connect_goal_db(goal_db)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO goal (id, title, body, prompt) "
            "VALUES (?, ?, ?, ?)",
            (GOAL_ROW_ID, title, body, prompt))
        conn.commit()
    finally:
        conn.close()


# -- formatting helpers --------------------------------------------------------

def _fmt_time(value) -> str:
    """Format a unix timestamp as UTC ISO text (empty when absent)."""
    if value is None:
        return ""
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(float(value)))
    except (ValueError, OSError):
        return str(value)


def _fmt_goal_line(goal: dict) -> str:
    """One goal as a compact single line for goal_list output."""
    parts = [
        "id=%s" % goal["id"],
        "title=%r" % goal["title"],
        "position=%g" % goal["position"],
        "workspace=%s" % (goal.get("workspace") or "-"),
        "instance=%s" % (goal.get("instance") or "-"),
        "created=%s" % _fmt_time(goal.get("created")),
        "updated=%s" % _fmt_time(goal.get("updated")),
        "exit_status=%s" % (goal.get("exit_status") or "-"),
    ]
    return "  - " + " ".join(parts)


def _fmt_goal_record(goal: dict) -> str:
    """The full catalogue record of one goal, one field per line.

    Path-bearing fields (``goal_db``) are deliberately omitted: tool
    results must never expose database names or filesystem paths.
    """
    lines = []
    for key in ("id", "title", "description", "column", "position",
                "workspace", "instance", "created", "updated",
                "started_at", "finished_at", "exit_status", "error"):
        value = goal.get(key)
        if key in ("created", "updated", "started_at", "finished_at"):
            value = _fmt_time(value)
        lines.append("  %s: %s" % (key, "" if value is None else value))
    return "\n".join(lines)


def _fmt_history_rows(rows: list[dict]) -> str:
    """History rows as compact lines (oldest first)."""
    if not rows:
        return "  (no history)"
    lines = []
    for row in rows:
        lines.append(
            "  - %s -> %s reason=%s exit_status=%s error=%s at=%s" % (
                row.get("from_column") or "(new)",
                row.get("to_column"),
                row.get("reason"),
                row.get("exit_status") or "-",
                row.get("error") or "-",
                _fmt_time(row.get("created")),
            ))
    return "\n".join(lines)


def _fmt_link_rows(store, links: list[dict]) -> str:
    """The goal's links as compact lines, target titles resolved."""
    if not links:
        return "  (no links)"
    lines = []
    for link in links:
        other = link["to_id"] if link["direction"] == "out" else link["from_id"]
        try:
            title = store.get_card(other)["title"]
        except Exception:  # noqa: BLE001 — the target goal is gone
            title = "(deleted)"
        lines.append("  - %s %s %s (%s)" % (
            link["direction"], link["kind"], other, title))
    return "\n".join(lines)


def _fmt_comment_rows(comments: list[dict]) -> str:
    """The goal's comments as compact lines (oldest first)."""
    if not comments:
        return "  (no comments)"
    lines = []
    for comment in comments:
        lines.append("  - [%s] %s: %s" % (
            _fmt_time(comment.get("created")),
            comment.get("author") or "-",
            comment.get("text") or "",
        ))
    return "\n".join(lines)


def _fmt_blocked_by(store, goal: dict) -> str:
    """Unmet dependency titles for a todo goal (empty when eligible).

    Only todo goals can be blocked; every other column renders empty.
    A dependency whose goal no longer exists renders as ``(deleted)``.
    """
    if goal.get("column") != "todo":
        return ""
    try:
        blocked = {entry["id"]: entry for entry in store.blocked_cards()}
    except Exception:  # noqa: BLE001 - degrade to no blocked info
        return ""
    entry = blocked.get(goal["id"])
    if not entry:
        return ""
    titles = [dep.get("title") or "(deleted)" for dep in entry["blocked_by"]]
    return ", ".join(titles)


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

def goal_list(store, column: str = None, search: str = None,
              limit: int = None, tag: str = None) -> str:
    """List goals grouped by column in board order."""
    column = str(column).strip() if column else None
    if column is not None and column not in COLUMNS:
        return (f"error: invalid column {column!r} "
                f"(allowed: {', '.join(COLUMNS)})")
    search = str(search).strip() if search else None
    tag = str(tag).strip().lower() if tag else None
    limit, error = _positive_int(limit, "limit", MAX_LIST_LIMIT)
    if error:
        return error
    if limit is None:
        limit = DEFAULT_LIST_LIMIT

    try:
        if tag:
            goals = store.cards_with_tag(tag)
        else:
            goals = store.list_cards()
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)

    if column:
        goals = [g for g in goals if g["column"] == column]
    if search:
        needle = search.lower()
        goals = [g for g in goals if needle in g["title"].lower()]

    total = len(goals)
    shown = goals[:limit]
    grouped: dict = {}
    for goal in shown:
        grouped.setdefault(goal["column"], []).append(goal)

    lines = []
    for name in COLUMNS:
        if column and name != column:
            continue
        group = grouped.get(name, [])
        lines.append("%s (%d):" % (name, len(group)))
        lines.extend(_fmt_goal_line(goal) for goal in group)
    if total > len(shown):
        lines.append(f"... {total - len(shown)} more goal(s) not shown "
                     f"(limit={limit})")
    return "\n".join(lines)


def _resolve_goal(store, goal_id: str = None, title: str = None):
    """Resolve (goal, error). goal_id wins over title; title must be unique."""
    goal_id = str(goal_id).strip() if goal_id else ""
    title = str(title).strip() if title else ""
    if not goal_id and not title:
        return None, "error: goal_id or title is required"
    try:
        if goal_id:
            return store.get_card(goal_id), None
        matches = [c for c in store.list_cards() if c["title"] == title]
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return None, _error(exc)
    if not matches:
        return None, f"error: no goal with title {title!r}"
    if len(matches) > 1:
        ids = ", ".join(c["id"] for c in matches)
        return None, (f"error: title {title!r} matches {len(matches)} goals "
                      f"({ids}); use goal_id instead")
    return matches[0], None


def goal_read(store, goal_id: str = None, title: str = None,
              history_limit: int = None) -> str:
    """Full detail for one goal: record + goal text + recent history."""
    history_limit, error = _positive_int(history_limit, "history_limit",
                                         MAX_HISTORY_LIMIT)
    if error:
        return error
    if history_limit is None:
        history_limit = DEFAULT_HISTORY_LIMIT

    goal, error = _resolve_goal(store, goal_id=goal_id, title=title)
    if error:
        return error

    text = read_goal_text(goal.get("goal_db"))
    try:
        history = store.card_history(goal["id"])
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)
    recent = history[-history_limit:]
    try:
        links = store.links_for_card(goal["id"])
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)
    try:
        comments = store.comments_for_card(goal["id"])
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)

    lines = ["goal:", _fmt_goal_record(goal), "", "goal:"]
    lines.append("  title: %s" % text["title"])
    lines.append("  body: %s" % (text["body"] or "(empty)"))
    lines.append("  prompt: %s" % (text["prompt"] or "(empty)"))
    lines.append("")
    lines.append("links:")
    lines.append(_fmt_link_rows(store, links))
    lines.append("")
    lines.append("blocked_by: %s" % _fmt_blocked_by(store, goal))
    lines.append("")
    lines.append("comments:")
    lines.append(_fmt_comment_rows(comments))
    lines.append("")
    lines.append("history (most recent %d of %d, oldest first):"
                 % (len(recent), len(history)))
    lines.append(_fmt_history_rows(recent))
    return "\n".join(lines)


def goal_create(store, title: str, description: str = None,
                goal_title: str = None, body: str = None,
                prompt: str = None, column: str = None,
                workspace: str = None, instance: str = None,
                position=None, feature_id: str = None) -> str:
    """Create a goal, then write its goal text.

    When ``feature_id`` is given the goal is a child of that feature
    (the feature must exist; the store raises for an unknown id).
    """
    title = str(title or "").strip()
    if not title:
        return "error: title must not be empty"
    column = str(column).strip() if column else "backlog"
    if column not in COLUMNS:
        return (f"error: invalid column {column!r} "
                f"(allowed: {', '.join(COLUMNS)})")
    if position is not None:
        try:
            position = float(position)
        except (TypeError, ValueError):
            return "error: position must be a number"
    feature_id = str(feature_id).strip() if feature_id else None

    try:
        goal = store.create_card(
            title,
            description=description or "",
            column=column,
            position=position,
            workspace=workspace,
            instance=instance,
            feature_id=feature_id,
        )
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)

    # Write the goal text into the eagerly-created per-goal goal database.
    try:
        write_goal_text(goal["goal_db"],
                        goal_title if goal_title else title,
                        body or "", prompt or "")
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)

    text = read_goal_text(goal["goal_db"])
    lines = ["created goal:", _fmt_goal_record(goal), "", "goal:"]
    lines.append("  title: %s" % text["title"])
    lines.append("  body: %s" % (text["body"] or "(empty)"))
    lines.append("  prompt: %s" % (text["prompt"] or "(empty)"))
    return "\n".join(lines)


def goal_update(store, goal_id: str, title: str = None,
                description: str = None, goal_title: str = None,
                body: str = None, prompt: str = None) -> str:
    """Edit an editable (backlog) goal's fields."""
    goal_id = str(goal_id or "").strip()
    if not goal_id:
        return "error: goal_id is required"

    try:
        goal = store.get_card(goal_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)

    if goal["column"] != EDITABLE_COLUMN:
        return (f"error: goal {goal_id} is in column {goal['column']}; "
                f"only {EDITABLE_COLUMN} goals are editable")

    if title is None and description is None and goal_title is None \
            and body is None and prompt is None:
        return "error: nothing to update (provide title, description, " \
               "goal_title, body, or prompt)"

    try:
        if title is not None or description is not None:
            goal = store.update_card(goal_id, title=title,
                                     description=description)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)

    # Rewrite the goal row when any goal field is given, or when the goal
    # title changed (the goal text title follows the goal title by default).
    if goal_title is not None or body is not None or prompt is not None \
            or title is not None:
        text = read_goal_text(goal.get("goal_db"))
        try:
            write_goal_text(
                goal["goal_db"],
                goal_title if goal_title is not None
                else (goal["title"] if title is not None else text["title"]),
                body if body is not None else text["body"],
                prompt if prompt is not None else text["prompt"],
            )
        except Exception as exc:  # noqa: BLE001 — degrade to a tool result
            return _error(exc)

    text = read_goal_text(goal.get("goal_db"))
    lines = ["updated goal:", _fmt_goal_record(goal), "", "goal:"]
    lines.append("  title: %s" % text["title"])
    lines.append("  body: %s" % (text["body"] or "(empty)"))
    lines.append("  prompt: %s" % (text["prompt"] or "(empty)"))
    return "\n".join(lines)


def goal_delete(store, goal_id: str) -> str:
    """Delete a goal; its history rows survive."""
    goal_id = str(goal_id or "").strip()
    if not goal_id:
        return "error: goal_id is required"
    try:
        goal = store.get_card(goal_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)
    try:
        store.delete_card(goal_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)
    return (f"deleted goal {goal_id} ({goal['title']!r}); "
            f"card_history rows survive")


def goal_move(store, goal_id: str, column: str, position=None) -> str:
    """Move or reorder a goal; the movement reason is 'user'."""
    goal_id = str(goal_id or "").strip()
    if not goal_id:
        return "error: goal_id is required"
    column = str(column or "").strip()
    if column not in COLUMNS:
        return (f"error: invalid column {column!r} "
                f"(allowed: {', '.join(COLUMNS)})")
    if position is not None:
        try:
            position = float(position)
        except (TypeError, ValueError):
            return "error: position must be a number"
    try:
        goal = store.move_card(goal_id, column, position=position,
                               reason="user")
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)
    return "moved goal %s (%r) to %s at position %g" % (
        goal["id"], goal["title"], goal["column"], goal["position"])

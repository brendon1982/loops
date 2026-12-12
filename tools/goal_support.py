"""Shared helpers for the core goal tools: goal-db access and formatting.

Split out of ``tools/goal_tools.py`` so the goal-text database helpers
(stdlib ``sqlite3``, board_api layout) and the output formatting helpers
live apart from the tool implementations. ``tools/goal_tools.py``
re-exports every name here, so ``from tools.goal_tools import ...``
keeps working unchanged.
"""

from __future__ import annotations

import os
import sqlite3
import time

from tools import sqlite_conn
from tools.goal_specs import GOAL_ROW_ID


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
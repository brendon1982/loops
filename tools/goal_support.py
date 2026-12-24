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

from tools import sqlite_conn
from tools.feature_tools import _fmt_time  # noqa: F401  (re-export)
from tools.goal_specs import GOAL_ROW_ID


# -- goal database helpers (stdlib sqlite3, board_api layout) -----------------

def _connect_goal_db(path: str) -> sqlite3.Connection:
    # WAL + synchronous=NORMAL (set by the factory); journal_mode is a
    # durable property of the database file, so this is a cheap no-op
    # once the goal DB has been switched to WAL.
    return sqlite_conn.connect(path)


def read_goal_text(goal_db: str) -> dict:
    """Return the goal row as {title, body} (empty when absent)."""
    if not goal_db or not os.path.isfile(goal_db):
        return {"title": "", "body": ""}
    conn = _connect_goal_db(goal_db)
    try:
        row = conn.execute(
            "SELECT title, body FROM goal WHERE id = ?",
            (GOAL_ROW_ID,),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return {"title": "", "body": ""}
    return {"title": row["title"], "body": row["body"]}


#: The cap on the latest-progress text shown by ``goal_read`` (lines).
PROGRESS_TEXT_MAX_LINES = 40


def read_iterations_summary(goal_db: str) -> dict:
    """Iteration rows and the latest progress text for one goal DB.

    Returns ``{"iterations": [rows], "progress": text}`` where each row
    is ``{number, status, steps, started, finished}``. An absent or
    unreadable goal DB, a missing table, or no rows all degrade to an
    empty summary — the ``goal_read`` result must never fail because of
    this section.
    """
    summary = {"iterations": [], "progress": ""}
    if not goal_db or not os.path.isfile(goal_db):
        return summary
    try:
        conn = _connect_goal_db(goal_db)
    except Exception:  # noqa: BLE001 - degrade to no iterations info
        return summary
    try:
        for row in conn.execute(
                "SELECT number, status, started, finished, steps "
                "FROM iterations ORDER BY number"):
            summary["iterations"].append({
                "number": row["number"],
                "status": row["status"],
                "started": row["started"],
                "finished": row["finished"],
                "steps": row["steps"],
            })
        # The latest progress record: the highest-round row (both
        # ``round`` and ``id`` are monotonic; round is the dimension
        # the record evolves along). An empty record degrades to "".
        row = conn.execute(
            "SELECT text FROM progress ORDER BY round DESC LIMIT 1"
        ).fetchone()
        if row is not None:
            summary["progress"] = row["text"] or ""
    except Exception:  # noqa: BLE001 - missing table or unreadable DB
        return {"iterations": [], "progress": ""}
    finally:
        conn.close()
    return summary


def _fmt_iterations_marker(summary: dict) -> str:
    """Compact run annotation for goal_list rows (empty when never run).

    Goals with iteration rows get e.g. ``run=2 iters / 62 steps``;
    goals that never ran (or whose goal DB is unreadable) render
    nothing at all. Reuses the same summary read as ``goal_read``, so
    the list never fails because of this annotation.
    """
    rows = summary.get("iterations") or []
    if not rows:
        return ""
    total_steps = sum(row.get("steps") or 0 for row in rows)
    return "run=%d iters / %d steps" % (len(rows), total_steps)


def write_goal_text(goal_db: str, title: str, body: str) -> None:
    """Write the goal row (INSERT OR REPLACE at the fixed row id)."""
    conn = _connect_goal_db(goal_db)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO goal (id, title, body) "
            "VALUES (?, ?, ?)",
            (GOAL_ROW_ID, title, body))
        conn.commit()
    finally:
        conn.close()


# -- formatting helpers --------------------------------------------------------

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
    if goal.get("_iterations_marker"):
        parts.append(goal["_iterations_marker"])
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


def _fmt_iterations_section(summary: dict) -> str:
    """The ``goal_read`` iterations section (empty when never run).

    Goals without iteration rows render nothing at all (not an empty
    placeholder): backlog and never-run goals have no iteration signal.
    """
    rows = summary.get("iterations") or []
    progress = summary.get("progress") or ""
    if not rows and not progress.strip():
        return ""
    total_steps = sum(row.get("steps") or 0 for row in rows)
    lines = ["iterations (%d):" % len(rows)]
    for row in rows:
        started = _fmt_time(row.get("started"))
        finished = _fmt_time(row.get("finished"))
        window = ""
        if started and finished:
            # Same-day windows drop the repeated date prefix.
            if started[:10] == finished[:10]:
                window = " (%s -> %s)" % (started[11:], finished)
            else:
                window = " (%s -> %s)" % (started, finished)
        lines.append("  #%s %s %s steps%s" % (
            row.get("number"), row.get("status") or "?",
            row.get("steps") or 0, window))
    lines.append("  total steps: %d" % total_steps)
    if progress.strip():
        text_lines = progress.strip().splitlines()
        shown = text_lines[:PROGRESS_TEXT_MAX_LINES]
        lines.append("")
        lines.append("latest progress (truncated, %d of %d lines):"
                     % (len(shown), len(text_lines)))
        lines.extend("  " + line for line in shown)
        if len(shown) < len(text_lines):
            lines.append("  ... (%d more lines truncated)"
                         % (len(text_lines) - len(shown)))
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

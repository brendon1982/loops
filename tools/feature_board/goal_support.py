"""Shared helpers for the core goal tools: goal-db access and formatting.

Split out of ``tools/feature_board/goal_tools.py`` so the goal-text database helpers
(stdlib ``sqlite3``, board_api layout) and the output formatting helpers
live apart from the tool implementations. ``tools/feature_board/goal_tools.py``
re-exports every name here, so ``from tools.feature_board.goal_tools import ...``
keeps working unchanged.
"""

from __future__ import annotations

import logging
import os
import sqlite3

from tools import sqlite_conn
from tools.feature_board.feature_tools import _fmt_time  # noqa: F401  (re-export)
from tools.feature_board.goal_specs import GOAL_ROW_ID


# -- goal database helpers (stdlib sqlite3, board_api layout) -----------------

def _connect_goal_db(path: str) -> sqlite3.Connection:
    # WAL + synchronous=NORMAL (set by the factory); journal_mode is a
    # durable property of the database file, so this is a cheap no-op
    # once the goal DB has been switched to WAL.
    return sqlite_conn.connect(path)


def read_goal_text(goal_db: str) -> dict:
    """Return the goal row as {title, body} (empty when absent).

    An existing-but-unreadable goal DB (corrupt file) also degrades
    to empty text so one tool call stays alive; the iterations
    summary reads the same file and marks it unavailable.
    """
    if not goal_db or not os.path.isfile(goal_db):
        return {"title": "", "body": ""}
    try:
        conn = _connect_goal_db(goal_db)
        try:
            row = conn.execute(
                "SELECT title, body FROM goal WHERE id = ?",
                (GOAL_ROW_ID,),
            ).fetchone()
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 - degrade to no goal text
        logger.debug("goal text read failed (%s); degrading",
                     goal_db, exc_info=True)
        return {"title": "", "body": ""}
    if row is None:
        return {"title": "", "body": ""}
    return {"title": row["title"], "body": row["body"]}


#: The cap on the latest-progress text shown by ``goal_read`` (lines).
PROGRESS_TEXT_MAX_LINES = 40

logger = logging.getLogger(__name__)


def read_iterations_summary(goal_db: str) -> dict:
    """Iteration rows and the latest progress text for one goal DB.

    Returns ``{"iterations": [rows], "progress": text, "progress_updated":
    stamp, "error": None}`` where each row is ``{number, status, steps,
    started, finished}``. ``error`` is a short marker (``"unavailable"``)
    when the goal DB exists but could not be read (missing table,
    corrupt file) — the surfaces render it distinctly from a never-ran
    goal, which has no rows and no error. An absent goal DB or no rows
    degrade to an empty summary — the ``goal_read`` result must never
    fail because of this section.
    """
    summary = {"iterations": [], "progress": "",
               "progress_updated": None, "error": None}
    if not goal_db or not os.path.isfile(goal_db):
        return summary
    conn = None
    try:
        conn = _connect_goal_db(goal_db)
        for row in conn.execute(
                "SELECT run_id, number, status, started, finished, steps "
                "FROM iterations ORDER BY run_id, number"):
            summary["iterations"].append({
                "number": row["number"],
                "status": row["status"],
                "started": row["started"],
                "finished": row["finished"],
                "steps": row["steps"],
                "run_id": row["run_id"],
            })
        # The latest progress record: the most recently *written* row.
        # ``round`` is not a recency signal — the production writer
        # appends review notes to the default round even after later
        # rounds exist — but ``updated`` is stamped on every write.
        row = conn.execute(
            "SELECT text, updated FROM progress ORDER BY updated DESC LIMIT 1"
        ).fetchone()
        if row is not None:
            summary["progress"] = row["text"] or ""
            summary["progress_updated"] = row["updated"]
    except Exception:  # noqa: BLE001 - missing table or unreadable DB
        logger.debug("goal DB summary read failed (%s); degrading",
                     goal_db, exc_info=True)
        # Keep whatever rows were read before the failure; the marker
        # says the read did not complete.
        summary["progress"] = ""
        summary["progress_updated"] = None
        summary["error"] = "unavailable"
    finally:
        if conn is not None:
            conn.close()
    return summary


def _fmt_iterations_marker(summary: dict) -> str:
    """Compact run annotation for goal_list rows (empty when never run).

    Goals with iteration rows get e.g. ``3 iters / 34 steps`` (total
    iteration rows across all runs — no per-run detail here); a goal
    whose DB exists but could not be read gets ``run=? iters`` so the
    unavailable state is distinct from never-ran. The list never fails
    because of this annotation.
    """
    if summary.get("error"):
        return "run=? iters"
    rows = summary.get("iterations") or []
    if not rows:
        return ""
    total_steps = sum(row.get("steps") or 0 for row in rows)
    return "%d %s / %d %s" % (
        len(rows), "iter" if len(rows) == 1 else "iters",
        total_steps, "step" if total_steps == 1 else "steps")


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

def _fmt_goal_line(goal: dict, annotation: str = "") -> str:
    """One goal as a compact single line for goal_list output.

    ``annotation`` is the caller-computed iteration marker (empty when
    there is none); the store's card dict is never mutated.
    """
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
    if annotation:
        parts.append(annotation)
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
    """The ``goal_read`` iterations section.

    A goal that never ran (no rows, no progress) renders nothing at
    all; a goal DB that exists but could not be read renders an
    explicit ``(unavailable ...)`` marker so the two states stay
    distinct. Iteration rows are keyed ``(run_id, number)`` and a
    retry run restarts numbering, so multiple runs get a grouping
    header that explains otherwise-duplicate ``#N`` lines.
    """
    if summary.get("error"):
        return "iterations: (unavailable — goal DB unreadable)"
    rows = summary.get("iterations") or []
    progress = summary.get("progress") or ""
    if not rows and not progress.strip():
        return ""
    total_steps = sum(row.get("steps") or 0 for row in rows)
    lines = ["iterations (%d):" % len(rows)]
    run_ids = {row.get("run_id") for row in rows}
    multi_run = len(run_ids) > 1
    for index, row in enumerate(rows):
        # With several runs the numbers repeat across runs; a short
        # run header on each group explains the duplicate numbers.
        if multi_run and (index == 0
                          or rows[index - 1].get("run_id") != row.get("run_id")):
            lines.append("  run=%s (numbering restarts each run):"
                         % (row.get("run_id") or "(unknown)"))
        lines.append("  #%s %s" % (
            row.get("number"), _fmt_iteration_row(row)))
    lines.append("  total steps: %d" % total_steps)
    if progress.strip():
        text_lines = progress.strip().splitlines()
        shown = text_lines[:PROGRESS_TEXT_MAX_LINES]
        truncated = len(shown) < len(text_lines)
        if truncated:
            count = "(truncated, %d of %d lines)" % (
                len(shown), len(text_lines))
        else:
            count = "(%d line%s)" % (len(shown), "" if len(shown) == 1 else "s")
        header = "latest progress %s" % count
        updated = _fmt_time(summary.get("progress_updated"))
        if updated:
            header += " (updated %s)" % updated
        lines.append("")
        lines.append(header + ":")
        lines.extend("  " + line for line in shown)
        if len(shown) < len(text_lines):
            lines.append("  ... (%d more lines truncated)"
                         % (len(text_lines) - len(shown)))
    return "\n".join(lines)


def _fmt_iteration_row(row: dict) -> str:
    """One iteration's status/steps/window as compact text.

    ``steps`` of NULL (an in-flight iteration, or one that never
    reported) renders as ``-`` rather than a misleading ``0``; an
    unfinished iteration shows its ``started`` timestamp instead of
    dropping the window entirely.
    """
    started = _fmt_time(row.get("started"))
    finished = _fmt_time(row.get("finished"))
    steps = row.get("steps")
    steps_text = "-" if steps is None else str(steps)
    window = ""
    if started and finished:
        # Same-day windows drop the repeated date prefix.
        if started[:10] == finished[:10]:
            window = " (%s -> %s)" % (started[11:], finished)
        else:
            window = " (%s -> %s)" % (started, finished)
    elif started:
        window = " (started %s)" % started
    return "%s %s steps%s" % (
        row.get("status") or "?", steps_text, window)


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

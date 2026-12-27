"""``goal_events`` — a goal's loop event stream from its goal database."""

from __future__ import annotations

import json
import os

from tools.board_insight.support import DEFAULT_EVENTS_LIMIT
from tools.board_insight.support import MAX_EVENTS_LIMIT
from tools.board_insight.support import MAX_PAYLOAD_CHARS
from tools.board_insight.support import _bounded_int
from tools.board_insight.support import _connect_readonly
from tools.board_insight.support import _non_negative_int
from ralphman.board import resolve_goal_db
from tools.feature_board.goal_tools import _fmt_time


def _fmt_payload(payload) -> str:
    """Render an event payload: parsed JSON compactly, else raw text."""
    if payload is None:
        return "-"
    text = payload if isinstance(payload, str) else str(payload)
    try:
        parsed = json.loads(text)
    except (ValueError, TypeError):
        rendered = text
    else:
        try:
            rendered = json.dumps(parsed, ensure_ascii=False,
                                  separators=(",", ":"))
        except (TypeError, ValueError):
            rendered = text
    if len(rendered) > MAX_PAYLOAD_CHARS:
        rendered = rendered[:MAX_PAYLOAD_CHARS] + "... (truncated)"
    return rendered


def goal_events(store, goal_id: str, iteration: int = None,
                kind: str = None, after: int = None,
                limit: int = None, tail: bool = None) -> str:
    """A goal's loop event stream, read from its goal database."""
    goal_id = str(goal_id or "").strip()
    if not goal_id:
        return "error: goal_id is required"
    iteration, error = _non_negative_int(iteration, "iteration")
    if error:
        return error
    kind = str(kind).strip() if kind else None
    after, error = _non_negative_int(after, "after")
    if error:
        return error
    limit, error = _bounded_int(limit, "limit", DEFAULT_EVENTS_LIMIT,
                                MAX_EVENTS_LIMIT)
    if error:
        return error
    if tail and after is not None:
        return "error: tail cannot be combined with after"

    try:
        goal = store.get_card(goal_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    goal_db = resolve_goal_db(goal.get("goal_db"), goal_id)
    if not goal_db or not os.path.isfile(goal_db):
        # Never echo the database path in tool results.
        return "error: no goal database for goal %s" % goal_id

    where = []
    params: list = []
    if iteration is not None:
        where.append("iteration = ?")
        params.append(iteration)
    if kind:
        where.append("kind = ?")
        params.append(kind)
    if after is not None:
        where.append("seq > ?")
        params.append(after)
    clause = (" WHERE " + " AND ".join(where)) if where else ""

    try:
        conn = _connect_readonly(goal_db)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)
    try:
        total = conn.execute(
            "SELECT COUNT(*) FROM events" + clause, params).fetchone()[0]
        if tail:
            rows = conn.execute(
                "SELECT seq, iteration, kind, step, payload, created "
                "FROM events" + clause + " ORDER BY seq DESC LIMIT ?",
                params + [limit]).fetchall()
            # Select the newest events, but render oldest-first so the
            # transcript still reads chronologically.
            rows = sorted(rows, key=lambda row: row["seq"])
        else:
            rows = conn.execute(
                "SELECT seq, iteration, kind, step, payload, created "
                "FROM events" + clause + " ORDER BY seq ASC LIMIT ?",
                params + [limit]).fetchall()
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)
    finally:
        conn.close()

    filters = []
    if iteration is not None:
        filters.append("iteration=%s" % iteration)
    if kind:
        filters.append("kind=%s" % kind)
    if after is not None:
        filters.append("after=%s" % after)
    filter_text = (" [%s]" % ", ".join(filters)) if filters else ""
    lines = ["events for goal %s (%r)%s: %d matching, showing %d "
             "(seq order)" % (goal_id, goal["title"], filter_text,
                              total, len(rows))]
    if not rows:
        lines.append("  (no events)")
        return "\n".join(lines)
    for row in rows:
        lines.append(
            "  - seq=%s iteration=%s kind=%s step=%s created=%s payload=%s"
            % (row["seq"],
               row["iteration"] if row["iteration"] is not None else "-",
               row["kind"] or "-",
               row["step"] if row["step"] is not None else "-",
               _fmt_time(row["created"]),
               _fmt_payload(row["payload"])))
    if total > len(rows):
        if tail:
            lines.append("... %d older event(s) not shown (tail, limit=%d)"
                         % (total - len(rows), limit))
        else:
            lines.append("... %d more event(s) not shown (limit=%d)"
                         % (total - len(rows), limit))
    return "\n".join(lines)

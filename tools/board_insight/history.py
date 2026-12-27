"""``board_history`` — the append-only ``card_history`` movement log."""

from __future__ import annotations

from tools.board_insight.support import DEFAULT_HISTORY_LIMIT
from tools.board_insight.support import MAX_HISTORY_LIMIT
from tools.board_insight.support import _board_connection
from tools.board_insight.support import _bounded_int
from tools.board_insight.support import _non_negative_int
from tools.feature_board.goal_tools import _fmt_time


def _card_titles(store) -> dict:
    """Map goal id -> title for every live goal (empty on failure)."""
    try:
        return {c["id"]: c["title"] for c in store.list_cards()}
    except Exception:  # noqa: BLE001 — titles are best-effort decoration
        return {}


def _fmt_history_row(row: dict, titles: dict) -> str:
    goal_id = row.get("card_id") or ""
    title = titles.get(goal_id)
    title_part = " title=%r" % title if title is not None \
        else " (goal deleted)"
    return (
        "  - %s%s %s -> %s reason=%s exit_status=%s error=%s at=%s" % (
            goal_id,
            title_part,
            row.get("from_column") or "(new)",
            row.get("to_column"),
            row.get("reason"),
            row.get("exit_status") or "-",
            row.get("error") or "-",
            _fmt_time(row.get("created")),
        ))


def board_history(store, goal_id: str = None, limit: int = None,
                  offset: int = None) -> str:
    """Goal movement history: per goal oldest-first, board-wide newest-first."""
    goal_id = str(goal_id).strip() if goal_id else ""
    limit, error = _bounded_int(limit, "limit", DEFAULT_HISTORY_LIMIT,
                                MAX_HISTORY_LIMIT)
    if error:
        return error
    offset, error = _non_negative_int(offset, "offset")
    if error:
        return error
    if offset is None:
        offset = 0

    try:
        titles = _card_titles(store)
        conn = _board_connection(store)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    try:
        if goal_id:
            rows = conn.execute(
                "SELECT card_id, from_column, to_column, reason, "
                "exit_status, error, created FROM card_history "
                "WHERE card_id = ? ORDER BY id ASC", (goal_id,)).fetchall()
            rows = [dict(row) for row in rows]
            total = len(rows)
            shown = rows[offset:offset + limit]
            header = ("history for goal %s (%d row(s), oldest first):"
                      % (goal_id, total))
            lines = [header]
            lines.extend(_fmt_history_row(row, titles) for row in shown)
            if total > offset + len(shown):
                lines.append("... %d more row(s) not shown (limit=%d, "
                             "offset=%d)" % (total - offset - len(shown),
                                             limit, offset))
            if not shown and offset == 0:
                lines.append("  (no history)")
            return "\n".join(lines)

        total = conn.execute(
            "SELECT COUNT(*) FROM card_history").fetchone()[0]
        rows = conn.execute(
            "SELECT card_id, from_column, to_column, reason, exit_status, "
            "error, created FROM card_history ORDER BY id DESC "
            "LIMIT ? OFFSET ?", (limit, offset)).fetchall()
        rows = [dict(row) for row in rows]
        header = ("board-wide history (%d row(s), newest first, "
                  "offset=%d):" % (total, offset))
        lines = [header]
        lines.extend(_fmt_history_row(row, titles) for row in rows)
        if offset + len(rows) < total:
            lines.append("... %d more row(s) not shown (limit=%d, offset=%d)"
                         % (total - offset - len(rows), limit, offset))
        if not rows:
            lines.append("  (no history)")
        return "\n".join(lines)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)
    finally:
        conn.close()

"""``board_stats`` — canned aggregates over the board catalogue."""

from __future__ import annotations

import os
import time

from ralphman.board import resolve_goal_db
from tools.board_insight.support import DAY_SECONDS
from tools.board_insight.support import _connect_readonly
from tools.feature_board.goal_tools import COLUMNS


def _median(values: list) -> float:
    """Median of a non-empty sorted list of numbers."""
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[middle])
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def _iteration_count(goal_db: str) -> int:
    """Number of rows in the goal's ``iterations`` table (0 when absent)."""
    if not goal_db or not os.path.isfile(goal_db):
        return 0
    try:
        conn = _connect_readonly(goal_db)
    except Exception:  # noqa: BLE001 — unreadable goal db counts as 0
        return 0
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM iterations").fetchone()[0]
    except Exception:  # noqa: BLE001 — missing table counts as 0
        return 0
    finally:
        conn.close()


def board_stats(store, since_days=None) -> str:
    """Canned aggregates over the board catalogue."""
    if since_days is not None:
        try:
            since_days = float(since_days)
        except (TypeError, ValueError):
            return "error: since_days must be a number"
        if since_days <= 0:
            return "error: since_days must be positive"

    try:
        cards = store.list_cards()
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    now = time.time()
    grouped = {name: [] for name in COLUMNS}
    for card in cards:
        grouped.setdefault(card["column"], []).append(card)

    lines = ["board stats (%d goal(s)):" % len(cards)]
    lines.append("goals per column:")
    for name in COLUMNS:
        lines.append("  %s: %d" % (name, len(grouped.get(name, []))))

    # Completion vs failure rate over finished goals (done + failed).
    done = len(grouped.get("done", []))
    failed = len(grouped.get("failed", []))
    finished = done + failed
    if finished:
        lines.append("finished goals: %d (done=%d, failed=%d)"
                     % (finished, done, failed))
        lines.append("completion rate: %.1f%% (done / finished)"
                     % (100.0 * done / finished))
        lines.append("failure rate: %.1f%% (failed / finished)"
                     % (100.0 * failed / finished))
    else:
        lines.append("finished goals: 0 (no completion/failure rate)")

    # Median and mean iteration count per done goal.
    counts = [_iteration_count(resolve_goal_db(card.get("goal_db"),
                                              card.get("id")))
              for card in grouped.get("done", [])]
    if counts:
        mean = sum(counts) / len(counts)
        lines.append("iterations per done goal: median=%.1f mean=%.1f "
                     "(n=%d)" % (_median(counts), mean, len(counts)))
    else:
        lines.append("iterations per done goal: n/a (no done goals)")

    # Oldest backlog item age in days.
    backlog = grouped.get("backlog", [])
    if backlog:
        oldest = min(backlog, key=lambda c: c.get("created") or 0.0)
        age_days = (now - (oldest.get("created") or now)) / DAY_SECONDS
        lines.append("oldest backlog item: %r age=%.1f days"
                     % (oldest["title"], age_days))
    else:
        lines.append("oldest backlog item: n/a (backlog empty)")

    # Goals started/finished, optionally restricted to a window.
    if since_days is not None:
        cutoff = now - since_days * DAY_SECONDS
        started = sum(1 for c in cards
                      if c.get("started_at") and c["started_at"] >= cutoff)
        finished_in = sum(1 for c in cards
                          if c.get("finished_at") and c["finished_at"] >= cutoff)
        lines.append("goals started in last %g day(s): %d"
                     % (since_days, started))
        lines.append("goals finished in last %g day(s): %d"
                     % (since_days, finished_in))
    else:
        started = sum(1 for c in cards if c.get("started_at"))
        finished_in = sum(1 for c in cards if c.get("finished_at"))
        lines.append("goals started (all time): %d" % started)
        lines.append("goals finished (all time): %d" % finished_in)

    return "\n".join(lines)

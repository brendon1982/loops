"""The three read-only insight board tools: history, events, stats.

Each tool is a pure function taking a ``BoardStore`` (obtained via
:func:`tools.board_support.get_board_store`) plus its arguments, and
returning a model-visible result string. Errors are always ``error: ...``
strings; no exception escapes a tool.

* ``board_history`` — the append-only ``card_history`` movement log
  (per card oldest-first, or board-wide newest-first with paging).
  Card ids are resolved to titles so the log stays readable even after
  a card is deleted.
* ``board_events`` — a card's loop event stream, read straight from the
  ``events`` table of the card's goal database (SQLite is the source of
  truth; the filesystem archive is derived and never read here).
* ``board_stats`` — canned aggregates over the board: per-column counts,
  completion vs failure rate, iteration-count statistics for done cards,
  oldest backlog age, and started/finished counts in a window.

Read-only contract
------------------

None of these tools ever mutates a database. The board catalogue is
opened through ``tools.sqlite_conn.connect(path, mode="readonly")``
(which builds the ``file:...?mode=ro`` URI and opens with ``uri=True``)
so a write attempt fails at the connection level, and the per-card goal
databases are opened the same way.

Registration
------------

The ``TOOL_SPEC``s are appended to the chat registry's ``TOOLS`` list
(``tools/chat_registry.py``); dispatch and labelling live in
``tools/core.py``. Board tools are chat-only and never registered for
the loops.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time

from tools import sqlite_conn
from tools.board_tools import COLUMNS, _fmt_time

#: Default and maximum number of history rows returned per call.
DEFAULT_HISTORY_LIMIT = 50
MAX_HISTORY_LIMIT = 200

#: Default and maximum number of events returned per call.
DEFAULT_EVENTS_LIMIT = 100
MAX_EVENTS_LIMIT = 500

#: Payloads longer than this are truncated with an explicit marker.
MAX_PAYLOAD_CHARS = 400

#: One day in seconds (for the ``since_days`` window and backlog age).
DAY_SECONDS = 86400.0


TOOL_SPEC_HISTORY = {
    "type": "function",
    "function": {
        "name": "board_history",
        "description": (
            "Read the card movement history (card_history log). With "
            "card_id, return that card's full history oldest first; "
            "without card_id, return board-wide history newest first "
            "with limit/offset paging. Card ids are resolved to titles "
            "so the log stays readable even for deleted cards."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "card_id": {
                    "type": "string",
                    "description": (
                        "Return only this card's history (oldest first). "
                        "Omit for board-wide history (newest first)."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "description": (
                        "Maximum rows to return (board-wide mode; "
                        "default 50, max 200)."
                    ),
                },
                "offset": {
                    "type": "integer",
                    "description": "Rows to skip (board-wide mode paging).",
                },
            },
            "additionalProperties": False,
        },
    },
}

TOOL_SPEC_EVENTS = {
    "type": "function",
    "function": {
        "name": "board_events",
        "description": (
            "Read a card's loop event stream from its goal database "
            "(SQLite is the source of truth). Events are returned in seq "
            "order with seq, iteration, kind, step, payload (parsed JSON "
            "when valid, raw text otherwise), and created timestamp. "
            "Optionally filter by iteration, kind, and/or a seq "
            "high-water mark (after)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "card_id": {
                    "type": "string",
                    "description": "The card whose events to read.",
                },
                "iteration": {
                    "type": "integer",
                    "description": "Only events from this iteration.",
                },
                "kind": {
                    "type": "string",
                    "description": "Only events with this kind.",
                },
                "after": {
                    "type": "integer",
                    "description": (
                        "Only events with seq greater than this value "
                        "(resume marker)."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "description": (
                        "Maximum events to return (default 100, max 500)."
                    ),
                },
            },
            "required": ["card_id"],
            "additionalProperties": False,
        },
    },
}

TOOL_SPEC_STATS = {
    "type": "function",
    "function": {
        "name": "board_stats",
        "description": (
            "Canned aggregates over the board: card counts per column, "
            "completion vs failure rate over finished cards, median and "
            "mean iteration count per done card, oldest backlog item "
            "age in days, and cards started/finished in the window. "
            "Optionally restrict the started/finished counts to a "
            "since_days window."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "since_days": {
                    "type": "number",
                    "description": (
                        "Restrict the started/finished counts to cards "
                        "started/finished within the last N days."
                    ),
                },
            },
            "additionalProperties": False,
        },
    },
}

#: The three insight board tool specs, in the order the goal lists them.
BOARD_INSIGHT_TOOL_SPECS = [
    TOOL_SPEC_HISTORY,
    TOOL_SPEC_EVENTS,
    TOOL_SPEC_STATS,
]


# -- read-only connection helpers ----------------------------------------------

def _connect_readonly(path: str) -> sqlite3.Connection:
    """Open ``path`` strictly read-only (writes fail at the connection).

    The factory builds the ``file:...?mode=ro`` URI (correct Windows
    path escaping) and opens with ``uri=True``.
    """
    return sqlite_conn.connect(path, mode="readonly")


def _board_connection(store):
    """A read-only connection to the board catalogue database."""
    return _connect_readonly(store.board_path)


def _non_negative_int(value, name: str):
    """Validate an optional non-negative int argument; (value, error)."""
    if value is None:
        return None, None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None, f"error: {name} must be an integer"
    if number < 0:
        return None, f"error: {name} must not be negative"
    return number, None


def _bounded_int(value, name: str, default: int, maximum: int):
    """Validate an optional limit argument; (value, error)."""
    number, error = _non_negative_int(value, name)
    if error:
        return None, error
    if number is None:
        return default, None
    if number == 0:
        return 0, None
    return min(number, maximum), None


# -- board_history --------------------------------------------------------------

def _card_titles(store) -> dict:
    """Map card id -> title for every live card (empty on failure)."""
    try:
        return {c["id"]: c["title"] for c in store.list_cards()}
    except Exception:  # noqa: BLE001 — titles are best-effort decoration
        return {}


def _fmt_history_row(row: dict, titles: dict) -> str:
    card_id = row.get("card_id") or ""
    title = titles.get(card_id)
    title_part = " title=%r" % title if title is not None \
        else " (card deleted)"
    return (
        "  - %s%s %s -> %s reason=%s exit_status=%s error=%s at=%s" % (
            card_id,
            title_part,
            row.get("from_column") or "(new)",
            row.get("to_column"),
            row.get("reason"),
            row.get("exit_status") or "-",
            row.get("error") or "-",
            _fmt_time(row.get("created")),
        ))


def board_history(store, card_id: str = None, limit: int = None,
                  offset: int = None) -> str:
    """Card movement history: per card oldest-first, board-wide newest-first."""
    card_id = str(card_id).strip() if card_id else ""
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
        if card_id:
            rows = conn.execute(
                "SELECT card_id, from_column, to_column, reason, "
                "exit_status, error, created FROM card_history "
                "WHERE card_id = ? ORDER BY id ASC", (card_id,)).fetchall()
            rows = [dict(row) for row in rows]
            total = len(rows)
            shown = rows[offset:offset + limit]
            header = ("history for card %s (%d row(s), oldest first):"
                      % (card_id, total))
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


# -- board_events -----------------------------------------------------------------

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


def board_events(store, card_id: str, iteration: int = None,
                 kind: str = None, after: int = None,
                 limit: int = None) -> str:
    """A card's loop event stream, read from its goal database."""
    card_id = str(card_id or "").strip()
    if not card_id:
        return "error: card_id is required"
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

    try:
        card = store.get_card(card_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    goal_db = card.get("goal_db")
    if not goal_db or not os.path.isfile(goal_db):
        return "error: no goal database for card %s (%s)" % (
            card_id, goal_db or "(missing goal_db)")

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
        rows = conn.execute(
            "SELECT seq, iteration, kind, step, payload, created FROM events"
            + clause + " ORDER BY seq ASC LIMIT ?",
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
    lines = ["events for card %s (%r)%s: %d matching, showing %d "
             "(seq order)" % (card_id, card["title"], filter_text,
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
        lines.append("... %d more event(s) not shown (limit=%d)"
                     % (total - len(rows), limit))
    return "\n".join(lines)


# -- board_stats -------------------------------------------------------------------

def _median(values: list) -> float:
    """Median of a non-empty sorted list of numbers."""
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[middle])
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def _iteration_count(goal_db: str) -> int:
    """Number of rows in the card's ``iterations`` table (0 when absent)."""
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

    lines = ["board stats (%d card(s)):" % len(cards)]
    lines.append("cards per column:")
    for name in COLUMNS:
        lines.append("  %s: %d" % (name, len(grouped.get(name, []))))

    # Completion vs failure rate over finished cards (done + failed).
    done = len(grouped.get("done", []))
    failed = len(grouped.get("failed", []))
    finished = done + failed
    if finished:
        lines.append("finished cards: %d (done=%d, failed=%d)"
                     % (finished, done, failed))
        lines.append("completion rate: %.1f%% (done / finished)"
                     % (100.0 * done / finished))
        lines.append("failure rate: %.1f%% (failed / finished)"
                     % (100.0 * failed / finished))
    else:
        lines.append("finished cards: 0 (no completion/failure rate)")

    # Median and mean iteration count per done card.
    counts = [_iteration_count(card.get("goal_db"))
              for card in grouped.get("done", [])]
    if counts:
        mean = sum(counts) / len(counts)
        lines.append("iterations per done card: median=%.1f mean=%.1f "
                     "(n=%d)" % (_median(counts), mean, len(counts)))
    else:
        lines.append("iterations per done card: n/a (no done cards)")

    # Oldest backlog item age in days.
    backlog = grouped.get("backlog", [])
    if backlog:
        oldest = min(backlog, key=lambda c: c.get("created") or 0.0)
        age_days = (now - (oldest.get("created") or now)) / DAY_SECONDS
        lines.append("oldest backlog item: %r age=%.1f days"
                     % (oldest["title"], age_days))
    else:
        lines.append("oldest backlog item: n/a (backlog empty)")

    # Cards started/finished, optionally restricted to a window.
    if since_days is not None:
        cutoff = now - since_days * DAY_SECONDS
        started = sum(1 for c in cards
                      if c.get("started_at") and c["started_at"] >= cutoff)
        finished_in = sum(1 for c in cards
                          if c.get("finished_at") and c["finished_at"] >= cutoff)
        lines.append("cards started in last %g day(s): %d"
                     % (since_days, started))
        lines.append("cards finished in last %g day(s): %d"
                     % (since_days, finished_in))
    else:
        started = sum(1 for c in cards if c.get("started_at"))
        finished_in = sum(1 for c in cards if c.get("finished_at"))
        lines.append("cards started (all time): %d" % started)
        lines.append("cards finished (all time): %d" % finished_in)

    return "\n".join(lines)

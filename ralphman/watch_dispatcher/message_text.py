#!/usr/bin/env python3
"""Formatting of the watch notification tool result (pure text).

Extracted from the delivery mixin so the notification-message text
lives in one cohesive module. Every function here is a pure formatter
or a best-effort fetch; none of them touches the chat store's
messages or the dispatcher's queueing machinery (that stays in
:mod:`~ralphman.watch_dispatcher.delivery`).

The result shape states, at a glance, how long the turn waited
(``Waited:`` — rendered by the shared helper in :mod:`shared.duration`),
which branch of the watch condition fired and the outcome (the goal
fire's outcome-led ``Goal:`` line; the feature fire's status + goals
summary), and the bounded recent history. The formatter never reads a
clock: the caller passes the fire moment (``fire_ts``) and the
best-effort fetches (history, goal-iteration count, feature cards).
"""

from __future__ import annotations

import time

from shared.duration import format_waited_line

from ._common import HISTORY_ROWS
from .evaluation import ITERATION_COMPLETED

#: The statuses a feature moves out of ``running`` for (the
#: ``left_running`` terminal-ish set; mirrors the dispatcher's
#: predicate — archiving counts: it is a move out of ``running``).
#: A fire with a status outside this set plus the needs-attention
#: flag was triggered by the flag.
TERMINALISH_STATUSES = ("complete", "attention", "draft", "archived")

#: The columns a goal may be counted as failed under in a feature's
#: goals summary (the fire's terminal column; any other non-terminal
#: column counts as in flight).
FAILED_COLUMN = "failed"

#: The column a goal is counted as done under in the goals summary.
DONE_COLUMN = "done"


def fmt_ts(value) -> str:
    """Format a stored unix timestamp as UTC text ("" when absent).

    Mirrors ``tools/feature_tools._fmt_time``: the dependency
    direction forbids ``ralphman`` importing the chat-tools tree,
    so the formatter is duplicated here rather than shared.
    """
    if value is None:
        return ""
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(float(value)))
    except (ValueError, OSError):
        return str(value)


def append_time_line(lines: list, label: str, value) -> None:
    """Append a ``label: time`` line when the timestamp is present.

    Every timestamp in the result is UTC; the header line states
    that once so individual lines stay unlabelled.
    """
    text = fmt_ts(value)
    if not text:
        return
    lines.append("%s: %s" % (label, text))


def _goal_outcome_line(target: dict, iterations) -> str:
    """The outcome-led ``Goal:`` line for a goal fire.

    ``Goal: "<title>" — DONE|FAILED after <N> iterations.`` The
    iteration count comes from the caller's best-effort fetch
    (``safe_iterations(card_id)`` — a count or ``None``); the count
    clause is omitted when it is unavailable.
    """
    outcome = "FAILED" if target.get("column") == FAILED_COLUMN else "DONE"
    text = 'Goal: "%s" — %s' % (target.get("title") or "", outcome)
    if isinstance(iterations, int) and iterations > 0:
        text += " after %d iteration%s" % (iterations,
                                           "" if iterations == 1 else "s")
    return text + "."


def _goals_summary_line(cards) -> str:
    """The one-line goals summary for a feature fire ("" when none).

    ``Goals: <done> done, <failed> FAILED ("title") — see goal <id>,
    <in flight> in flight.`` Failed goals are named (first two, then
    an overflow count); a feature with no goals renders no line.
    """
    done = 0
    failed = []
    in_flight = 0
    for card in cards or []:
        column = card.get("column")
        if column == DONE_COLUMN:
            done += 1
        elif column == FAILED_COLUMN:
            failed.append(card)
        else:
            in_flight += 1
    total = done + len(failed) + in_flight
    if not total:
        return ""
    text = "Goals: %d done" % done
    if failed:
        named = ", ".join('"%s" (%s)' % (card.get("title") or "",
                                         card.get("id") or "")
                          for card in failed[:2])
        extra = len(failed) - 2
        if extra > 0:
            named += " (+%d more)" % extra
        text += ", %d FAILED — %s (see goal)" % (len(failed), named)
    text += ", %d in flight." % in_flight
    return text


def _trigger_line(target: dict, failed_cards) -> str:
    """The needs-attention trigger explanation (leads with failures).

    When the feature's goals carry failed ones, the line names them
    first (the failure is the signal the agent needs); otherwise the
    plain flag explanation renders.
    """
    base = ("while the feature is still '%s'."
            % target.get("status"))
    if not failed_cards:
        return ("Trigger: a goal of this feature failed "
                "(needs-attention flag set) %s" % base)
    named = ", ".join('"%s" (%s)' % (card.get("title") or "",
                                     card.get("id") or "")
                      for card in failed_cards[:2])
    extra = len(failed_cards) - 2
    if extra > 0:
        named += " (+%d more)" % extra
    return ("Trigger: a goal of this feature failed — %s "
            "(needs-attention flag set) %s" % (named, base))


def _iteration_header(sub: dict) -> str:
    """The header line of an ``iteration_completed`` fire (goal or feature)."""
    if sub["target_kind"] == "goal":
        return ("Watch fired: goal %s finished an iteration "
                "(all times UTC)." % sub["target_id"])
    return ("Watch fired: a goal of feature %s finished an iteration "
            "(all times UTC)." % sub["target_id"])


def _iteration_lines(sub: dict, target, event: dict) -> list:
    """The iteration-context lines of an ``iteration_completed`` fire.

    Goal identity (id + the re-read record's title when available),
    the iteration number, the iteration's status, and the step count
    (omitted when the event carries none). ``target`` may be ``None``
    (the delivery path renders straight from the event).
    """
    lines = []
    title = (target or {}).get("title")
    if sub["target_kind"] == "goal":
        lines.append("Goal: %s%s" % (
            sub["target_id"],
            ' ("%s")' % title if title else ""))
    else:
        lines.append("Feature: %s%s" % (
            sub["target_id"],
            ' ("%s")' % title if title else ""))
        lines.append("Status: %s" % (target or {}).get("status", "-"))
    lines.append("Iteration: %s" % (event.get("iteration") if
                                    isinstance(event.get("iteration"), int)
                                    else "-"))
    lines.append("Iteration status: %s" % (event.get("status") or "-"))
    steps = event.get("steps")
    if isinstance(steps, int):
        lines.append("Steps: %d" % steps)
    return lines


def format_result(sub: dict, target: dict, safe_history, *,
                  fire_ts=None, safe_iterations=None,
                  safe_feature_cards=None) -> str:
    """The bounded notification result (outcome + waited + history).

    ``iteration_completed`` fire (goal or feature): an edge condition
    — the durable event is the record — so the result renders from
    the event context stamped on the subscription (``iteration``,
    ``status``, ``steps``), with the re-read record supplying the
    identity lines, the ``Waited:`` line, and the history.

    Goal fire: the header, then the outcome-led ``Goal:`` line
    (DONE/FAILED + iteration count), the extra-signal lines
    (Column/Exit status/Error, the work stamps), the ``Waited:``
    line, then the bounded history rows. Feature fire: the header,
    title/status/flag lines (the trigger explanation leads with the
    failed goals when the feature carries any), the ``Waited:``
    line, the goals summary, the created/updated stamps, then the
    history rows. The standalone registration line is gone — its
    information lives inside the ``Waited:`` line's parentheses.

    Purity contract: this function never reads a clock and never
    raises. The caller supplies:

    * ``fire_ts`` — the fire moment (the subscription's ``fired_at``)
      the ``Waited:`` line's end anchor and day comparison use;
      ``target``'s finish/update stamp is the fallback, and with
      neither the line is omitted entirely;
    * ``safe_iterations(card_id)`` — the best-effort goal-iteration
      count (an int or ``None``);
    * ``safe_feature_cards(feature_id)`` — the best-effort list of
      the feature's cards (for the goals summary; ``None``/``[]``
      omits the line).
    """
    if safe_iterations is None:
        safe_iterations = lambda card_id: None  # noqa: E731
    if safe_feature_cards is None:
        safe_feature_cards = lambda feature_id: None  # noqa: E731
    lines = []
    if sub.get("condition") == ITERATION_COMPLETED:
        event = sub.get("iteration_event") or {}
        lines.append(_iteration_header(sub))
        lines.extend(_iteration_lines(sub, target, event))
        end_ts = sub.get("fired_at") or (
            (target or {}).get("finished_at")
            or (target or {}).get("updated"))
        waited = format_waited_line(sub.get("created"), end_ts,
                                    fire_ts if fire_ts is not None
                                    else end_ts)
        if waited:
            lines.append(waited)
        kind = "card" if sub["target_kind"] == "goal" else "feature"
        history = safe_history(kind, sub["target_id"])
    elif sub["target_kind"] == "goal":
        lines.append("Watch fired: goal %s reached '%s' "
                     "(all times UTC)."
                     % (sub["target_id"], target["column"]))
        iterations = safe_iterations(sub["target_id"])
        lines.append(_goal_outcome_line(target, iterations))
        lines.append("Column: %s" % target["column"])
        if target.get("exit_status"):
            lines.append("Exit status: %s" % target["exit_status"])
        if target.get("error"):
            lines.append("Error: %s" % target["error"])
        append_time_line(lines, "Started", target.get("started_at"))
        append_time_line(lines, "Finished", target.get("finished_at"))
        append_time_line(lines, "Updated", target.get("updated"))
        end_ts = _end_anchor(sub, target)
        waited = format_waited_line(sub.get("created"), end_ts,
                                    fire_ts if fire_ts is not None
                                    else end_ts)
        if waited:
            lines.append(waited)
        history = safe_history("card", sub["target_id"])
    else:
        lines.append("Watch fired: feature %s status is '%s' "
                     "(all times UTC)."
                     % (sub["target_id"], target["status"]))
        lines.append("Feature: %s" % target["title"])
        lines.append("Status: %s" % target["status"])
        cards = safe_feature_cards(sub["target_id"]) or []
        failed_cards = [card for card in cards
                        if card.get("column") == FAILED_COLUMN]
        if target.get("needs_attention"):
            lines.append("Needs attention: yes")
            if target["status"] not in TERMINALISH_STATUSES:
                lines.append(_trigger_line(target, failed_cards))
        end_ts = _end_anchor(sub, target)
        waited = format_waited_line(sub.get("created"), end_ts,
                                    fire_ts if fire_ts is not None
                                    else end_ts)
        if waited:
            lines.append(waited)
        summary = _goals_summary_line(cards)
        if summary:
            lines.append(summary)
        append_time_line(lines, "Created", target.get("created"))
        append_time_line(lines, "Updated", target.get("updated"))
        history = safe_history("feature", sub["target_id"])
    if history:
        lines.append("")
        lines.append("Recent history:")
        for row in history:
            at = fmt_ts(row.get("created"))
            suffix = " at=%s" % at if at else ""
            lines.append("- %s -> %s (%s)%s"
                         % (row.get("from_column") or "-",
                            row.get("to_column") or "-",
                            row.get("reason") or "-",
                            suffix))
    return "\n".join(lines)


def _end_anchor(sub: dict, target: dict):
    """The ``Waited:`` line's end anchor (fire moment, best-effort).

    The subscription's ``fired_at`` is the fire moment; a target's
    finish/update stamp is the fallback (the replay path may render
    after a restart). ``None`` omits the whole line.
    """
    return (sub.get("fired_at") or target.get("finished_at")
            or target.get("updated"))


def safe_history(store, kind: str, target_id: str) -> list:
    """The last :data:`HISTORY_ROWS` history rows (best-effort)."""
    try:
        if kind == "card":
            rows = store.card_history(target_id)
        else:
            rows = store.feature_history(target_id)
    except Exception:  # noqa: BLE001 - history is decoration
        return []
    return rows[-HISTORY_ROWS:]


def safe_goal_iterations(store, card_id: str):
    """The goal's iteration count (best-effort; ``None`` when unknown).

    Counts the rows of the goal database's ``iterations`` table —
    every engine run's iterations share one number space (migration
    10 keyed them on ``(run_id, number)``), so the row count IS the
    iteration count. The goal DB is migrated through the store's own
    seam before reading (the raw-connect rule: a fast path that skips
    the DB entirely is fine; one that skips the migration step is
    not); a missing file or any read failure returns ``None`` (the
    outcome line simply carries no count).
    """
    path = _goal_db_path_for(store, card_id)
    if not path:
        return None
    try:
        from tools import sqlite_conn

        try:
            store._migrate_goal_db(path)  # noqa: SLF001 - store seam
        except Exception:  # noqa: BLE001 - a broken migration degrades
            pass
        with sqlite_conn.connect(path, mode="reader",
                                 journal_mode="OFF") as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM iterations").fetchone()
        return int(row[0]) if row else None
    except Exception:  # noqa: BLE001 - the count is decoration
        return None


def _goal_db_path_for(store, card_id: str):
    """The resolved goal-DB path for one card ("" when unresolvable)."""
    try:
        import os

        from ralphman.board import resolve_goal_db
        card = store.get_card(card_id)
        path = resolve_goal_db(card.get("goal_db"), card_id)
        if path and os.path.isfile(path):
            return path
    except Exception:  # noqa: BLE001 - a vanished card has no count
        return None
    return None


def safe_feature_cards(store, feature_id: str) -> list:
    """The feature's cards (best-effort; ``[]`` when unreadable)."""
    try:
        return store.cards_for_feature(feature_id) or []
    except Exception:  # noqa: BLE001 - the summary is decoration
        return []

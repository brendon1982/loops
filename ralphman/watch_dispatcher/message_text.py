#!/usr/bin/env python3
"""Formatting of the watch notification tool result (pure text).

Extracted from the delivery mixin so the notification-message text
lives in one cohesive module. Every function here is a pure formatter
or a best-effort history fetch; none of them touches the chat store's
messages or the dispatcher's queueing machinery (that stays in
:mod:`~ralphman.watch_dispatcher.delivery`).
"""

from __future__ import annotations

import time

from ._common import HISTORY_ROWS

#: The statuses a feature moves out of ``running`` for (the
#: ``left_running`` terminal-ish set; mirrors the dispatcher's
#: predicate). A fire with a status outside this set plus the
#: needs-attention flag was triggered by the flag.
TERMINALISH_STATUSES = ("complete", "attention", "draft", "reviewing")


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


def format_result(sub: dict, target: dict, safe_history) -> str:
    """The bounded notification result (final record + history rows).

    Mirrors the old ``goal_watch`` output shape: the final record
    (the goal card / the feature) plus the last few history rows.
    Every timestamp is UTC; the header line says so once.

    ``safe_history(kind, target_id)`` is the caller's best-effort
    history fetch (see ``DeliveryMixin._safe_history``); it returns a
    list of history-row dicts and never raises.
    """
    lines = []
    if sub["target_kind"] == "goal":
        lines.append("Watch fired: goal %s reached '%s' "
                     "(all times UTC)."
                     % (sub["target_id"], target["column"]))
        lines.append("Goal: %s" % target["title"])
        lines.append("Column: %s" % target["column"])
        if target.get("exit_status"):
            lines.append("Exit status: %s" % target["exit_status"])
        if target.get("error"):
            lines.append("Error: %s" % target["error"])
        append_time_line(lines, "Started", target.get("started_at"))
        append_time_line(lines, "Finished", target.get("finished_at"))
        append_time_line(lines, "Updated", target.get("updated"))
        history = safe_history("card", sub["target_id"])
    else:
        lines.append("Watch fired: feature %s status is '%s' "
                     "(all times UTC)."
                     % (sub["target_id"], target["status"]))
        lines.append("Feature: %s" % target["title"])
        lines.append("Status: %s" % target["status"])
        if target.get("needs_attention"):
            lines.append("Needs attention: yes")
            if target["status"] not in TERMINALISH_STATUSES:
                lines.append(
                    "Trigger: a goal of this feature failed "
                    "(needs-attention flag set) while the "
                    "feature is still '%s'." % target["status"])
        append_time_line(lines, "Created", target.get("created"))
        append_time_line(lines, "Updated", target.get("updated"))
        history = safe_history("feature", sub["target_id"])
    append_time_line(lines, "Watch registered", sub.get("created"))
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

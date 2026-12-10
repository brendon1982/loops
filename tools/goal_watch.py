"""The goal-watching board tool: ``goal_watch``.

The tool is a pure function taking a ``BoardStore`` (obtained via
:func:`tools.board_support.get_board_store`) plus its arguments, and
returning a model-visible result string. Errors are always ``error: ...``
strings; no exception escapes a tool.

``goal_watch`` blocks until a goal reaches a terminal state and returns
the outcome:

* ``until`` — ``done``, ``failed``, or ``any`` (default ``any``; ``any``
  means the goal leaves ``wip``, i.e. reaches ``done`` or ``failed``);
* ``timeout_s`` — maximum seconds to wait (default 300, hard maximum
  1800).

The goal's column is polled every ~2 seconds (a cheap single-row read).
An optional ``cancel_check`` callable (the same pattern ``run_command``
uses) is polled between reads; when it returns true the wait stops and a
clear "cancelled" result is returned. On timeout the goal's current
state is returned with an explicit ``timed_out: true`` marker — that is
a result, not an error. A goal that is already terminal (or already
past the watched state) returns immediately.

The output is the final goal record (column, exit_status, error,
started_at, finished_at) plus the goal's most recent history rows.

Read-only contract
------------------

The tool never mutates any database: it only reads the goal row and the
goal's history.

Registration
------------

The ``TOOL_SPEC`` is appended to the chat registry's ``TOOLS`` list
(``tools/chat_registry.py``); dispatch and labelling live in
``tools/core.py``. Goal tools are chat-only and never registered for
the loops.
"""

from __future__ import annotations

import time

from tools.board_support import get_board_store  # noqa: F401  (convention)
from tools.goal_tools import _fmt_history_rows, _fmt_time

#: The terminal columns a goal can reach.
TERMINAL_COLUMNS = ("done", "failed")

#: The column a goal leaves when it reaches a terminal state.
ACTIVE_COLUMN = "wip"

#: Poll interval between single-row goal reads (seconds).
POLL_INTERVAL_S = 2.0

#: Default and hard-maximum wait (seconds).
DEFAULT_TIMEOUT_S = 300.0
MAX_TIMEOUT_S = 1800.0

#: Number of most-recent history rows included in the output.
HISTORY_ROWS = 5

TOOL_SPEC_WATCH = {
    "type": "function",
    "function": {
        "name": "goal_watch",
        "description": (
            "Block until one goal reaches a terminal state and return "
            "the outcome. 'until' selects the target: 'done', "
            "'failed', or 'any' (default; the goal leaves 'wip', i.e. "
            "reaches done or failed). 'timeout_s' caps the wait "
            "(default 300, maximum 1800); on timeout the goal's "
            "current state is returned with a 'timed_out: true' "
            "marker. A goal already in the target state returns "
            "immediately. Returns the final goal record (column, "
            "exit_status, error, started_at, finished_at) plus the "
            "goal's most recent history rows."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "goal_id": {
                    "type": "string",
                    "description": "The goal id (required).",
                },
                "until": {
                    "type": "string",
                    "enum": ["done", "failed", "any"],
                    "description": (
                        "The terminal state to wait for (default "
                        "'any': the goal leaves 'wip')."
                    ),
                },
                "timeout_s": {
                    "type": "number",
                    "description": (
                        "Maximum seconds to wait (default 300, hard "
                        "maximum 1800)."
                    ),
                },
            },
            "required": ["goal_id"],
            "additionalProperties": False,
        },
    },
}

#: The watch goal tool spec (a single spec, kept as a list for the
#: registry-append convention used by the other goal tool modules).
GOAL_WATCH_TOOL_SPECS = [TOOL_SPEC_WATCH]


# -- helpers -------------------------------------------------------------------

def _validate_until(until):
    """Return the normalised ``until`` value, or an error string."""
    until = str(until or "").strip().lower() or "any"
    if until not in ("done", "failed", "any"):
        return "error: invalid until %r (allowed: done, failed, any)" % until
    return until


def _validate_timeout(timeout_s):
    """Return the bounded timeout in seconds, or an error string."""
    if timeout_s is None:
        return DEFAULT_TIMEOUT_S
    try:
        timeout = float(timeout_s)
    except (TypeError, ValueError):
        return "error: timeout_s must be a number"
    if timeout <= 0:
        return "error: timeout_s must be positive"
    if timeout > MAX_TIMEOUT_S:
        return "error: timeout_s exceeds the hard maximum of %g seconds" % (
            MAX_TIMEOUT_S,)
    return timeout


def _is_target(goal: dict, until: str) -> bool:
    """Whether the goal's column satisfies the ``until`` condition."""
    column = goal.get("column")
    if until == "any":
        return column != ACTIVE_COLUMN
    return column == until


def _fmt_watch_result(goal: dict, history: list[dict], *,
                      timed_out: bool, cancelled: bool,
                      waited_s: float) -> str:
    """The final goal record plus recent history as a result string."""
    lines = []
    if cancelled:
        lines.append("cancelled: stopped waiting for goal %s"
                     % goal.get("id"))
    elif timed_out:
        lines.append("timed_out: true (goal %s did not reach the target "
                     "state within the timeout)" % goal.get("id"))
    else:
        lines.append("goal %s reached %s" % (goal.get("id"),
                                             goal.get("column")))
    lines.append("  waited: %.1fs" % waited_s)
    lines.append("  column: %s" % (goal.get("column") or ""))
    lines.append("  exit_status: %s" % (goal.get("exit_status") or "-"))
    lines.append("  error: %s" % (goal.get("error") or "-"))
    lines.append("  started_at: %s" % (
        _fmt_time(goal.get("started_at")) or "-"))
    lines.append("  finished_at: %s" % (
        _fmt_time(goal.get("finished_at")) or "-"))
    lines.append("  recent history:")
    lines.append(_fmt_history_rows(history[-HISTORY_ROWS:]))
    return "\n".join(lines)


# -- the tool --------------------------------------------------------------------

def goal_watch(store, goal_id: str, until: str = None,
               timeout_s: float = None, cancel_check=None,
               sleep=time.sleep, monotonic=time.monotonic) -> str:
    """Block until one goal reaches a terminal state; return the outcome.

    ``sleep`` and ``monotonic`` are injectable (defaults ``time.sleep``
    and ``time.monotonic``) so tests can drive the polling loop without
    real waiting.
    """
    goal_id = str(goal_id or "").strip()
    if not goal_id:
        return "error: goal_id is required"

    until = _validate_until(until)
    if isinstance(until, str) and until.startswith("error:"):
        return until
    timeout = _validate_timeout(timeout_s)
    if isinstance(timeout, str):
        return timeout

    try:
        goal = store.get_card(goal_id)  # existence check
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    started = monotonic()
    deadline = started + timeout

    while True:
        if _is_target(goal, until):
            try:
                history = store.card_history(goal_id)
            except Exception as exc:  # noqa: BLE001 — degrade to a result
                history = []
                note = " (history unavailable: %s: %s)" % (
                    type(exc).__name__, exc)
            else:
                note = ""
            result = _fmt_watch_result(goal, history, timed_out=False,
                                       cancelled=False,
                                       waited_s=monotonic() - started)
            return result + note

        if cancel_check is not None and cancel_check():
            return _fmt_watch_result(goal, [], timed_out=False,
                                     cancelled=True,
                                     waited_s=monotonic() - started)

        remaining = deadline - monotonic()
        if remaining <= 0:
            try:
                history = store.card_history(goal_id)
            except Exception:  # noqa: BLE001 — history is decoration
                history = []
            return _fmt_watch_result(goal, history, timed_out=True,
                                     cancelled=False,
                                     waited_s=monotonic() - started)

        sleep(min(POLL_INTERVAL_S, remaining))
        try:
            goal = store.get_card(goal_id)
        except Exception as exc:  # noqa: BLE001 — degrade to a tool result
            return "error: %s: %s" % (type(exc).__name__, exc)

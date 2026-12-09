"""The card-watching board tool: ``board_watch``.

The tool is a pure function taking a ``BoardStore`` (obtained via
:func:`tools.board_support.get_board_store`) plus its arguments, and
returning a model-visible result string. Errors are always ``error: ...``
strings; no exception escapes a tool.

``board_watch`` blocks until a card reaches a terminal state and returns
the outcome:

* ``until`` — ``done``, ``failed``, or ``any`` (default ``any``; ``any``
  means the card leaves ``wip``, i.e. reaches ``done`` or ``failed``);
* ``timeout_s`` — maximum seconds to wait (default 300, hard maximum
  1800).

The card's column is polled every ~2 seconds (a cheap single-row read).
An optional ``cancel_check`` callable (the same pattern ``run_command``
uses) is polled between reads; when it returns true the wait stops and a
clear "cancelled" result is returned. On timeout the card's current
state is returned with an explicit ``timed_out: true`` marker — that is
a result, not an error. A card that is already terminal (or already
past the watched state) returns immediately.

The output is the final card record (column, exit_status, error,
started_at, finished_at) plus the card's most recent history rows.

Read-only contract
------------------

The tool never mutates any database: it only reads the card row and the
card's history.

Registration
------------

The ``TOOL_SPEC`` is appended to the chat registry's ``TOOLS`` list
(``tools/chat_registry.py``); dispatch and labelling live in
``tools/core.py``. Board tools are chat-only and never registered for
the loops.
"""

from __future__ import annotations

import time

from tools.board_support import get_board_store  # noqa: F401  (convention)
from tools.board_tools import _fmt_history_rows, _fmt_time

#: The terminal columns a card can reach.
TERMINAL_COLUMNS = ("done", "failed")

#: The column a card leaves when it reaches a terminal state.
ACTIVE_COLUMN = "wip"

#: Poll interval between single-row card reads (seconds).
POLL_INTERVAL_S = 2.0

#: Default and hard-maximum wait (seconds).
DEFAULT_TIMEOUT_S = 300.0
MAX_TIMEOUT_S = 1800.0

#: Number of most-recent history rows included in the output.
HISTORY_ROWS = 5

TOOL_SPEC_WATCH = {
    "type": "function",
    "function": {
        "name": "board_watch",
        "description": (
            "Block until one board card reaches a terminal state and "
            "return the outcome. 'until' selects the target: 'done', "
            "'failed', or 'any' (default; the card leaves 'wip', i.e. "
            "reaches done or failed). 'timeout_s' caps the wait "
            "(default 300, maximum 1800); on timeout the card's "
            "current state is returned with a 'timed_out: true' "
            "marker. A card already in the target state returns "
            "immediately. Returns the final card record (column, "
            "exit_status, error, started_at, finished_at) plus the "
            "card's most recent history rows."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "card_id": {
                    "type": "string",
                    "description": "The card id (required).",
                },
                "until": {
                    "type": "string",
                    "enum": ["done", "failed", "any"],
                    "description": (
                        "The terminal state to wait for (default "
                        "'any': the card leaves 'wip')."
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
            "required": ["card_id"],
            "additionalProperties": False,
        },
    },
}

#: The watch board tool spec (a single spec, kept as a list for the
#: registry-append convention used by the other board tool modules).
BOARD_WATCH_TOOL_SPECS = [TOOL_SPEC_WATCH]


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


def _is_target(card: dict, until: str) -> bool:
    """Whether the card's column satisfies the ``until`` condition."""
    column = card.get("column")
    if until == "any":
        return column != ACTIVE_COLUMN
    return column == until


def _fmt_watch_result(card: dict, history: list[dict], *,
                      timed_out: bool, cancelled: bool,
                      waited_s: float) -> str:
    """The final card record plus recent history as a result string."""
    lines = []
    if cancelled:
        lines.append("cancelled: stopped waiting for card %s"
                     % card.get("id"))
    elif timed_out:
        lines.append("timed_out: true (card %s did not reach the target "
                     "state within the timeout)" % card.get("id"))
    else:
        lines.append("card %s reached %s" % (card.get("id"),
                                             card.get("column")))
    lines.append("  waited: %.1fs" % waited_s)
    lines.append("  column: %s" % (card.get("column") or ""))
    lines.append("  exit_status: %s" % (card.get("exit_status") or "-"))
    lines.append("  error: %s" % (card.get("error") or "-"))
    lines.append("  started_at: %s" % (
        _fmt_time(card.get("started_at")) or "-"))
    lines.append("  finished_at: %s" % (
        _fmt_time(card.get("finished_at")) or "-"))
    lines.append("  recent history:")
    lines.append(_fmt_history_rows(history[-HISTORY_ROWS:]))
    return "\n".join(lines)


# -- the tool --------------------------------------------------------------------

def board_watch(store, card_id: str, until: str = None,
                timeout_s: float = None, cancel_check=None,
                sleep=time.sleep, monotonic=time.monotonic) -> str:
    """Block until one card reaches a terminal state; return the outcome.

    ``sleep`` and ``monotonic`` are injectable (defaults ``time.sleep``
    and ``time.monotonic``) so tests can drive the polling loop without
    real waiting.
    """
    card_id = str(card_id or "").strip()
    if not card_id:
        return "error: card_id is required"

    until = _validate_until(until)
    if isinstance(until, str) and until.startswith("error:"):
        return until
    timeout = _validate_timeout(timeout_s)
    if isinstance(timeout, str):
        return timeout

    try:
        card = store.get_card(card_id)  # existence check
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    started = monotonic()
    deadline = started + timeout

    while True:
        if _is_target(card, until):
            try:
                history = store.card_history(card_id)
            except Exception as exc:  # noqa: BLE001 — degrade to a result
                history = []
                note = " (history unavailable: %s: %s)" % (
                    type(exc).__name__, exc)
            else:
                note = ""
            result = _fmt_watch_result(card, history, timed_out=False,
                                       cancelled=False,
                                       waited_s=monotonic() - started)
            return result + note

        if cancel_check is not None and cancel_check():
            return _fmt_watch_result(card, [], timed_out=False,
                                     cancelled=True,
                                     waited_s=monotonic() - started)

        remaining = deadline - monotonic()
        if remaining <= 0:
            try:
                history = store.card_history(card_id)
            except Exception:  # noqa: BLE001 — history is decoration
                history = []
            return _fmt_watch_result(card, history, timed_out=True,
                                     cancelled=False,
                                     waited_s=monotonic() - started)

        sleep(min(POLL_INTERVAL_S, remaining))
        try:
            card = store.get_card(card_id)
        except Exception as exc:  # noqa: BLE001 — degrade to a tool result
            return "error: %s: %s" % (type(exc).__name__, exc)
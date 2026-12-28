"""The goal-watching board tool: ``goal_watch``.

The tool is a pure function taking a ``BoardStore`` (obtained via
:func:`tools.feature_board.board_support.get_board_store`) plus its arguments, and
returning a model-visible result string. Errors are always ``error: ...``
strings; no exception escapes a tool.

``goal_watch`` follows the register-and-return contract: it
writes one ``watch_subscriptions`` row through the shared contract in
:mod:`tools.feature_board.watch_support` and returns immediately —

* ``goal_id`` — the goal to watch (required);
* ``until``   — ``any`` (default; the goal leaves ``wip``, i.e.
  reaches ``done`` or ``failed``) or ``iteration_completed`` (fires
  when the goal's current loop iteration finishes, whatever that
  iteration's status). The backend vocabulary keeps every condition,
  but the tool spec surfaces only these two.

The result arrives later as an injected tool result: the dispatcher
evaluates pending subscriptions when the goal transitions and
delivers it to the chat. There is no polling
loop, no blocking, and no timeout parameter — the wait is unbounded by
design and durability replaces it (the subscription survives restarts).

``iteration_completed`` is one-shot: the subscription is consumed when
it fires, so an agent wanting continued coverage must re-register
(another ``iteration_completed`` or ``any``).

Duplicate registrations are rejected at registration time: re-watching
the same goal with the same condition while a pending subscription
exists does not insert a second row — the tool answers the duplicate
call with an ``error:`` result in the same turn (it must never park:
the delivery answers the original call's id, so a parked duplicate
could only dangle forever).

Expiry is lazy: when the watched goal is deleted, its pending
subscriptions never fire — the dispatcher marks them ``expired`` at
fire time via :func:`tools.feature_board.watch_support.expire_pending_for`.

Read-only contract
------------------

The tool never mutates the goal or the board catalogue: it only reads
the goal row (existence check) and writes its own subscription row.

Registration
------------

The ``TOOL_SPEC`` is appended to the chat registry's ``TOOLS`` list
(``tools/chat_support/chat_registry.py``); dispatch and labelling live in
``tools/core.py``. Goal tools are chat-only and never registered for
the loops.
"""

from __future__ import annotations

from tools.feature_board.board_support import get_board_store  # noqa: F401  (convention)
from tools.feature_board.watch_support import (
    DUPLICATE,
    format_duplicate_error,
    format_registration,
    register_subscription,
)

#: The terminal columns a goal can reach.
TERMINAL_COLUMNS = ("done", "failed")

#: The column a goal leaves when it reaches a terminal state.
ACTIVE_COLUMN = "wip"

TOOL_SPEC_WATCH = {
    "type": "function",
    "function": {
        "name": "goal_watch",
        "description": (
            "Register a watch on one goal; you will be notified when "
            "the goal's condition is met. 'until' selects the "
            "condition: 'any' (default; the goal reaches a terminal "
            "outcome — it leaves 'wip', i.e. reaches done or failed) "
            "or 'iteration_completed' (fires when any iteration of "
            "the goal finishes, whatever that iteration's status — "
            "including an errored iteration or the run completing). "
            "This call parks the turn: the watch registers and the "
            "conversation waits — when the condition fires, the "
            "dispatcher appends the result against this call and the "
            "conversation continues, and you respond then. The fired "
            "result states how long the wait took and the goal's "
            "outcome. 'iteration_completed' is one-shot: the "
            "subscription is consumed when it fires — re-register "
            "(another 'iteration_completed' or 'any') for continued "
            "coverage. Never poll a watched condition; the watch is "
            "the mechanism. The watch survives restarts. If the goal "
            "is deleted before the condition is met, the watch "
            "expires silently."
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
                    "enum": ["any", "iteration_completed"],
                    "description": (
                        "The condition to watch for (default 'any': "
                        "the goal leaves 'wip'; "
                        "'iteration_completed' fires when any "
                        "iteration of it finishes)."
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


# -- the tool --------------------------------------------------------------------

def goal_watch(store, goal_id: str, until: str = None,
               chat_id: str = None, tool_call_id: str = None) -> str:
    """Register a watch on one goal; return the registration result.

    Thin tool on top of the shared contract in
    :mod:`tools.feature_board.watch_support` (``feature_watch`` builds on
    the same contract). Returns immediately — no polling, no blocking,
    no timeout.

    ``tool_call_id`` is dispatch context (the id of the model's watch
    tool call), not a model-supplied argument: it is recorded on the
    subscription row so the delivery replay can find the notification
    result in the chat. It is deliberately NOT part of the JSON tool
    spec.
    """
    goal_id = str(goal_id or "").strip()
    if not goal_id:
        return "error: goal_id is required"

    sub_id, error = register_subscription(
        store, chat_id, "goal", goal_id, until, call_id=tool_call_id)
    if error == DUPLICATE:
        # The duplicate is answered in the same turn (an ``error:``
        # result does not park): the existing subscription delivers
        # against the original call, never this one.
        condition = str(until or "").strip().lower() or "any"
        return format_duplicate_error("goal", goal_id, condition, sub_id)
    if error is not None:
        return error
    return format_registration("goal", goal_id,
                               str(until or "").strip().lower() or "any",
                               sub_id)

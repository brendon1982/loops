"""The feature-watching board tool: ``feature_watch``.

The tool is a pure function taking a ``BoardStore`` (obtained via
:func:`tools.feature_board.board_support.get_board_store`) plus its arguments, and
returning a model-visible result string. Errors are always ``error: ...``
strings; no exception escapes a tool.

``feature_watch`` follows the register-and-return contract
through the shared contract in :mod:`tools.feature_board.watch_support` and returns
immediately —

* ``feature_id`` — the feature to watch (required);
* ``until``      — ``any`` (alias for ``left_running``, the default;
  the feature leaves ``running`` for any terminal-ish status —
  ``complete``, ``attention``, back to ``draft``, or archived — or a
  goal fails) or ``iteration_completed`` (fires when any of the
  feature's goals finishes a loop iteration, whatever that iteration's
  status). The backend vocabulary keeps every condition, but the tool
  spec surfaces only these two.

The result arrives later as an injected tool result: the dispatcher
evaluates pending subscriptions when the feature transitions and
delivers it to the chat. There is no polling loop, no
blocking, and no timeout parameter — the wait is unbounded by design
and durability replaces it (the subscription survives restarts).

``iteration_completed`` is one-shot: the subscription is consumed when
it fires, so an agent wanting continued coverage must re-register
(another ``iteration_completed`` or ``any``).

Duplicate registrations are rejected at registration time: re-watching
the same feature with the same condition while a pending subscription
exists does not insert a second row — the tool answers the duplicate
call with an ``error:`` result in the same turn (it must never park:
the delivery answers the original call's id, so a parked duplicate
could only dangle forever).

Expiry is lazy: when the watched feature is deleted, its pending
subscriptions never fire — the dispatcher marks them ``expired`` at
fire time via :func:`tools.feature_board.watch_support.expire_pending_for`.

The fired notification's result is formatted by the dispatcher itself
(:class:`ralphman.watch_dispatcher.delivery.DeliveryMixin`); this
module registers the subscription and nothing else.

Read-only contract
------------------

The tool never mutates the feature or the board catalogue: it only
reads the feature row (existence check) and writes its own
subscription row.

Registration
------------

The ``TOOL_SPEC`` is appended to the chat registry's ``TOOLS`` list
(``tools/chat_support/chat_registry.py``); dispatch and labelling live in
``tools/core.py``. Feature tools are chat-only and never registered for
the loops.
"""

from __future__ import annotations

from tools.feature_board.board_support import get_board_store  # noqa: F401  (convention)
from tools.feature_board.watch_support import (
    DUPLICATE,
    format_duplicate_error,
    format_registration,
    register_subscription,
    validate_condition,
)

#: The statuses a feature leaves ``running`` for (the ``left_running``
#: condition's terminal-ish set; mirrors the dispatcher's predicate —
#: archiving counts: it is a move out of ``running``).
LEFT_RUNNING_STATUSES = ("complete", "attention", "draft", "archived")

TOOL_SPEC_WATCH = {
    "type": "function",
    "function": {
        "name": "feature_watch",
        "description": (
            "Register a watch on one feature; you will be notified "
            "when the feature's condition is met. 'until' selects the "
            "condition: 'any' (default; the feature reaches a terminal "
            "outcome — it leaves 'running' for 'complete', "
            "'attention', 'draft', or archived, or a goal fails) or "
            "'iteration_completed' (fires when any iteration of the "
            "feature's goals finishes, whatever that iteration's "
            "status — including an errored iteration or the run "
            "completing). This call parks the turn: the watch "
            "registers and the conversation waits — when the "
            "condition fires, the dispatcher appends the result "
            "against this call and the conversation continues, and "
            "you respond then. The fired result states how long the "
            "wait took, the feature's status, and its goals summary. "
            "'iteration_completed' is one-shot: the subscription is "
            "consumed when it fires — re-register (another "
            "'iteration_completed' or 'any') for continued coverage. "
            "Never poll a watched condition; the watch is the "
            "mechanism. The watch survives restarts. If the feature "
            "is deleted before the condition is met, the watch "
            "expires silently."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "feature_id": {
                    "type": "string",
                    "description": "The feature id (required).",
                },
                "until": {
                    "type": "string",
                    "enum": ["any", "iteration_completed"],
                    "description": (
                        "The condition to watch for (default 'any': "
                        "the feature leaves 'running' or a goal "
                        "fails; 'iteration_completed' fires when any "
                        "iteration of its goals finishes)."
                    ),
                },
            },
            "required": ["feature_id"],
            "additionalProperties": False,
        },
    },
}

#: The watch feature tool spec (a single spec, kept as a list for the
#: registry-append convention used by the other feature tool modules).
FEATURE_WATCH_TOOL_SPECS = [TOOL_SPEC_WATCH]


# -- the tool --------------------------------------------------------------------

def feature_watch(store, feature_id: str, until: str = None,
                  chat_id: str = None, tool_call_id: str = None) -> str:
    """Register a watch on one feature; return the registration result.

    Thin tool on top of the shared contract in
    :mod:`tools.feature_board.watch_support` (the same contract ``goal_watch`` uses).
    Returns immediately — no polling, no blocking, no timeout.

    ``tool_call_id`` is dispatch context (the id of the model's watch
    tool call), not a model-supplied argument: it is recorded on the
    subscription row so the delivery replay can find the notification
    result in the chat. It is deliberately NOT part of the JSON tool
    spec.
    """
    feature_id = str(feature_id or "").strip()
    if not feature_id:
        return "error: feature_id is required"

    sub_id, error = register_subscription(
        store, chat_id, "feature", feature_id, until, call_id=tool_call_id)
    # The stored condition is the normalised one (``any`` is stored as
    # its alias target ``left_running``); the result strings name the
    # stored condition. A duplicate registration is rejected by the
    # contract with an ``error:`` result answered in this same turn
    # (the existing subscription delivers against the original call).
    condition = validate_condition("feature", until)
    if not isinstance(condition, str) or condition.startswith("error:"):
        condition = str(until or "").strip().lower() or "left_running"
    if error == DUPLICATE:
        return format_duplicate_error("feature", feature_id,
                                      condition, sub_id)
    if error is not None:
        return error
    return format_registration("feature", feature_id, condition, sub_id)

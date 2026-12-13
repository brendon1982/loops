"""The feature-watching board tool: ``feature_watch``.

The tool is a pure function taking a ``BoardStore`` (obtained via
:func:`tools.board_support.get_board_store`) plus its arguments, and
returning a model-visible result string. Errors are always ``error: ...``
strings; no exception escapes a tool.

``feature_watch`` follows the register-and-return contract
through the shared contract in :mod:`tools.watch_support` and returns
immediately —

* ``feature_id`` — the feature to watch (required);
* ``until``      — ``complete``, ``attention``, or ``any`` (alias for
  ``left_running``, the default; the feature leaves ``running`` for any
  terminal-ish status — ``complete``, ``attention``, or back to
  ``draft``/``reviewing`` — so one watch catches both success and
  failure).

The result arrives later as an injected tool result: the dispatcher
evaluates pending subscriptions when the feature transitions and
delivers it to the chat. There is no polling loop, no
blocking, and no timeout parameter — the wait is unbounded by design
and durability replaces it (the subscription survives restarts).

Expiry is lazy: when the watched feature is deleted, its pending
subscriptions never fire — the dispatcher marks them ``expired`` at
fire time via :func:`tools.watch_support.expire_pending_for`.

Result formatting on fire
-------------------------

:func:`format_feature_result` renders the fired notification's bounded
result (consumed by the dispatcher): the feature record
(status, needs_attention, description) plus recent feature history
rows and the feature's pipeline-run summary — bounded, mirroring the
``goal_watch`` output shape.

Read-only contract
------------------

The tool never mutates the feature or the board catalogue: it only
reads the feature row (existence check) and writes its own
subscription row.

Registration
------------

The ``TOOL_SPEC`` is appended to the chat registry's ``TOOLS`` list
(``tools/chat_registry.py``); dispatch and labelling live in
``tools/core.py``. Feature tools are chat-only and never registered for
the loops.
"""

from __future__ import annotations

from tools.board_support import get_board_store  # noqa: F401  (convention)
from tools.feature_tools import (
    _fmt_feature_record,
    _fmt_history_rows,
    _fmt_time,
    _positive_int,
)
from tools.watch_support import (
    format_registration,
    register_subscription,
    validate_condition,
)

#: The statuses a feature leaves ``running`` for (the ``left_running``
#: condition's terminal-ish set; mirrors the dispatcher's predicate).
LEFT_RUNNING_STATUSES = ("complete", "attention", "draft", "reviewing")

#: Default and maximum number of history rows the fired result carries.
DEFAULT_HISTORY_LIMIT = 5
MAX_HISTORY_LIMIT = 20

#: Default and maximum number of pipeline runs the fired result carries.
DEFAULT_RUNS_LIMIT = 5
MAX_RUNS_LIMIT = 20

TOOL_SPEC_WATCH = {
    "type": "function",
    "function": {
        "name": "feature_watch",
        "description": (
            "Register a watch on one feature and return immediately; "
            "you will be notified when the feature's condition is met. "
            "'until' selects the condition: 'complete', 'attention' "
            "(includes failed pipelines), or 'any' (default; the "
            "feature leaves 'running' for any terminal-ish status, so "
            "one watch catches both success and failure). The "
            "notification arrives later as an injected result — the "
            "watch survives restarts and never blocks. If the feature "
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
                    "enum": ["complete", "attention", "any"],
                    "description": (
                        "The condition to watch for (default 'any': "
                        "the feature leaves 'running')."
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
    :mod:`tools.watch_support` (the same contract ``goal_watch`` uses).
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
    if error is not None:
        return error
    # The stored condition is the normalised one (``any`` is stored as
    # its alias target ``left_running``); the registration string names
    # the stored condition.
    condition = validate_condition("feature", until)
    if not isinstance(condition, str) or condition.startswith("error:"):
        condition = str(until or "").strip().lower() or "left_running"
    return format_registration("feature", feature_id, condition, sub_id)


# -- result formatting on fire (consumed by the dispatcher) -----------------------

def format_feature_result(store, feature_id: str,
                          history_limit: int = None,
                          runs_limit: int = None) -> str:
    """The bounded fired-notification result for one feature.

    Mirrors the ``goal_watch`` output shape: the feature record
    (status, needs_attention, description) plus recent feature history
    rows and the feature's pipeline-run summary. Every section is
    bounded and best-effort — a broken read degrades to a placeholder
    line, never an exception.
    """
    history_limit, error = _positive_int(history_limit, "history_limit",
                                         MAX_HISTORY_LIMIT)
    if error:
        return error
    if history_limit is None:
        history_limit = DEFAULT_HISTORY_LIMIT
    runs_limit, error = _positive_int(runs_limit, "runs_limit",
                                      MAX_RUNS_LIMIT)
    if error:
        return error
    if runs_limit is None:
        runs_limit = DEFAULT_RUNS_LIMIT

    lines = ["Watch fired: feature %s." % feature_id]
    try:
        feature = store.get_feature(feature_id)
    except Exception as exc:  # noqa: BLE001 — the record is decoration
        lines.append("Feature record unavailable: %s: %s"
                     % (type(exc).__name__, exc))
        feature = None
    if feature is not None:
        lines.append("Feature: %s" % feature.get("title"))
        lines.append("Status: %s" % feature.get("status"))
        lines.append("Needs attention: %s"
                     % ("yes" if feature.get("needs_attention") else "no"))
        description = str(feature.get("description") or "").strip()
        if description:
            lines.append("Description: %s" % description)
        lines.append("")
        lines.append("Feature record:")
        lines.append(_fmt_feature_record(feature))

    lines.append("")
    lines.append("Recent history (most recent %d, oldest first):"
                 % history_limit)
    try:
        history = store.feature_history(feature_id)
    except Exception as exc:  # noqa: BLE001 — history is decoration
        lines.append("  (history unavailable: %s: %s)"
                     % (type(exc).__name__, exc))
        history = []
    recent = history[-history_limit:]
    lines.append(_fmt_history_rows(recent))

    lines.append("")
    lines.append("Pipeline runs (most recent %d, newest first):"
                 % runs_limit)
    try:
        runs = store.list_pipeline_runs(feature_id)
    except Exception as exc:  # noqa: BLE001 — runs are decoration
        lines.append("  (pipeline runs unavailable: %s: %s)"
                     % (type(exc).__name__, exc))
        runs = []
    if not runs:
        lines.append("  (no pipeline runs)")
    else:
        for run in list(reversed(runs))[:runs_limit]:
            lines.append(
                "  - run id=%s round=%s status=%s outcome=%s started=%s "
                "finished=%s" % (
                    run.get("id"), run.get("round"),
                    run.get("status") or "-", run.get("outcome") or "-",
                    _fmt_time(run.get("started")) or "-",
                    _fmt_time(run.get("finished")) or "-",
                ))
        total = len(runs)
        if total > runs_limit:
            lines.append("... %d more run(s) not shown (runs_limit=%d)"
                         % (total - runs_limit, runs_limit))
    return "\n".join(lines)
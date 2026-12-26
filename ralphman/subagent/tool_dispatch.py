"""The subagent's per-run tool dispatch (extracted from the runner).

This module owns the whole tool-call layer of one subagent run: the
tool-call registry's dispatch (read, write, bash), the terminal
``subagent_report`` tool (which ends the run and carries the structured
result), the ``compact`` tool (the model-triggered version of the
runner's own compaction), and the ``context_window_stats`` tool (the
read-only figures for the run's live context state). The runner keeps
the iteration loop, the chat call, and the pre-flight guards; this
module is where a model tool call becomes a side effect (or a figure)
and a transcript row.

The runner imports the dispatch entry point (:func:`_execute_calls`)
and re-exports the tool-name constants it handles itself.
"""

import json
import logging

from shared.context_overflow import SUBAGENT_CONTEXT_OVERFLOW_ERROR
from shared.context_stats import (
    CONTEXT_WINDOW_STATS_TOOL_NAME,
    build_context_stats,
)
from shared.duplicates import (
    ACTION_BLOCK,
    ACTION_STOP,
    ACTION_WARN,
    DuplicateState,
    DuplicateThresholds,
    command_key,
    evaluate_call,
)
from shared.normalization import normalize_tool_result
from tools.subagent_registry import execute_tool

from .runner_state import (
    _announced_without_result,
    _persist_pairs,
    _RunContext,
)

logger = logging.getLogger("ralphman.subagent.runner")

#: Tool names the runner handles itself or gates specially.
COMPACT_TOOL_NAME = "compact"
REPORT_TOOL_NAME = "subagent_report"
#: The chat-context tools are not routable for a subagent (the chat
#: identity does not exist in this context); the duplicate ladder
#: never fires on them and dispatch reports them unknown.
CHAT_ONLY_TOOLS = frozenset({"chat_rename", "set_workspace_scope"})


# -- tool execution -------------------------------------------------------------


def _context_stats_result(context: _RunContext,
                          api_messages: list) -> str:
    """The ``context_window_stats`` tool result, JSON-serialized.

    Built from the run's live state: the settings trio, the run's
    :class:`NudgeDecision` (last report, observed growth, nudged flag),
    and the SAME pre-flight estimate ``_preflight_overflow`` computes
    (:func:`shared.context_overflow.estimate` from the nudge anchor and
    the estimate marker) — one estimate, never a second derivation, so
    the tool's figure can never disagree with the runner's refusal.
    The ``estimate_basis`` field marks the figure as the engine's
    estimate; without a usable anchor the estimate/room fields are
    ``None`` while the exact lines still compute.
    """
    from shared.context_overflow import estimate as overflow_estimate

    settings = context.settings
    stats = build_context_stats(
        context_window=settings.context_window,
        max_tokens=settings.max_tokens,
        last_prompt_tokens=overflow_estimate(
            context.nudge.last_prompt_tokens, api_messages,
            context.observed_len),
        observed_growth=context.nudge.observed_growth,
        appended_delta_tokens=0,
        nudge_fired=context.nudge.nudged)
    stats["estimate_basis"] = "runner_preflight_estimate"
    return json.dumps(stats)


def _execute_calls(store, run_id: str, context: _RunContext,
                   calls: list[dict],
                   api_messages: list | None = None) -> dict | None:
    """Execute one assistant turn's calls; ``None`` to keep iterating.

    Returns ``{"status": "report"}`` when the model filed
    ``subagent_report`` (the run ends there — the remaining calls in
    the batch get a not-run placeholder), ``{"status": "cancelled"}``
    when a cancel landed mid-batch, or ``{"status": "stop"}`` when the
    duplicate ladder stopped the run. Every announced call leaves the
    batch with a persisted result before any of those outcomes is
    returned (the transcript is well-formed at every instant).

    ``api_messages`` (optional) is the iteration's current API view:
    the ``context_window_stats`` branch anchors its estimate on it (the
    same anchor/estimate the pre-flight guard uses).
    """
    settings = context.settings
    thresholds = DuplicateThresholds(
        enabled=settings.duplicate_detection_enabled,
        warn_at=settings.duplicate_warn_at,
        block_at=settings.duplicate_block_at,
        stop_at=settings.duplicate_stop_at)
    pending: list[tuple[str, str]] = []  # (call_id, result) to persist

    for call in calls:
        call_id = call["id"]
        name = call["function"]["name"]
        raw_arguments = call["function"]["arguments"]

        if context.stuck:
            pending.append((call_id,
                            "error: run stopped after a duplicate loop; "
                            "this command was not run"))
        elif context.cancelled():
            pending.append((call_id,
                            "error: the run was cancelled before this "
                            "call ran"))
        elif name == COMPACT_TOOL_NAME:
            pending.append((call_id,
                            _run_compact(context, raw_arguments)))
        elif name == REPORT_TOOL_NAME:
            pending.append((call_id, _file_report(context, raw_arguments)))
            if context.report is not None:
                # File the pending results, then end the run on the
                # report.
                _persist_pairs(store, run_id, pending)
                return {"status": "report"}
        elif name in CHAT_ONLY_TOOLS:
            pending.append((call_id, "error: unknown tool %r" % name))
        elif name == CONTEXT_WINDOW_STATS_TOOL_NAME:
            # Read-only stats: no workspace scope, no side effects.
            # The estimate comes from the runner's own pre-flight
            # state — one estimate, not two.
            pending.append((call_id,
                            _context_stats_result(context, api_messages)))
        else:
            result = _run_tool(context, name, raw_arguments, thresholds)
            pending.append((call_id, result))

        # Persist the batch-so-far after every call so a crash between
        # calls never leaves a dangling announced call. Skip while a
        # stop is pending: the terminal transition owns the flush, so
        # no result is ever persisted twice.
        if pending and not context.stuck:
            _persist_pairs(store, run_id, pending)
            pending.clear()

    # The terminal transitions persist whatever the batch left pending
    # (the stop path's trailing block placeholder; the cancel path's
    # remaining batch) — one flush owner per outcome, no double rows.
    if context.stuck:
        _persist_pairs(store, run_id, pending)
        return {"status": "stop", "error": context.stuck}
    if context.cancelled():
        _persist_pairs(store, run_id, pending)
        return {"status": "cancelled",
                "interrupted_ids": _announced_without_result(store, run_id)}
    return None


def _run_compact(context: _RunContext, raw_arguments: str) -> str:
    """The compact branch: validate, run the run-scoped callable."""
    from .tools_exec import parse_arguments

    try:
        arguments = parse_arguments(raw_arguments)
    except ValueError as exc:
        return "error: tool arguments are not valid JSON: %s" % exc
    try:
        record = context.compact_fn(arguments.get("summary") or "")
    except Exception as exc:  # noqa: BLE001 — never escape a tool
        return "error: %s: %s" % (type(exc).__name__, exc)
    ids = record.get("tool_call_ids") or []
    # Defensive: ``make_run_compact_fn`` raises ``ValueError`` when
    # nothing is compactable (the except branch turns it into an
    # ``error:`` result), so a successful record always carries ids.
    # The zero-count branch can only fire if the callable misbehaves.
    if not ids:
        logger.error("subagent run %s: compact returned an empty "
                     "record", context.run_id)
        return "error: nothing to compact"
    # The compaction is the pressure relief: re-arm the nudge guard so
    # a later threshold crossing may nudge again (the loop engine's
    # re-arm; avoids the chat's first-nudge-disarms-forever bug).
    if context.nudge is not None:
        context.nudge.nudged = False
        context.nudge.last_prompt_tokens = None
    return "compacted %d tool result(s)" % len(ids)


def _file_report(context: _RunContext, raw_arguments: str) -> str:
    """The ``subagent_report`` branch: capture, validate, confirm.

    The arguments are captured on the context (the runner persists
    them on the run record at the terminal transition); the registry's
    thin recorder validates the shape — an invalid filing is an
    ``error:`` result and the run keeps going (the model gets to fix
    it), so a bad report never ends a run.
    """
    from .tools_exec import parse_arguments

    try:
        arguments = parse_arguments(raw_arguments)
    except ValueError as exc:
        return "error: tool arguments are not valid JSON: %s" % exc
    from tools.subagent.report import subagent_report as record_report
    confirmation = record_report(arguments)
    if confirmation.startswith("error:"):
        return confirmation
    context.report = arguments
    return confirmation


def _run_tool(context: _RunContext, name: str, raw_arguments: str,
              thresholds: DuplicateThresholds) -> str:
    """Ladder-check one registry tool call, run it; return its result.

    The ladder state map lives on the run context (run-lifetime): a
    subagent repeats identical calls one-per-iteration, so a per-batch
    map would reset the count every call and the stop rung would
    never be reached (the chat engine can get away with a per-turn map
    only because its stop rung is far higher).
    """
    from .tools_exec import parse_arguments, registry_kwargs

    try:
        arguments = parse_arguments(raw_arguments)
    except ValueError as exc:
        return "error: tool arguments are not valid JSON: %s" % exc
    key = command_key(name, arguments, shell_kind=context.shell_kind)
    decision_state = (context.duplicate_states.get(key)
                      if key is not None else None)
    decision = evaluate_call(decision_state, thresholds=thresholds)
    if decision.action in (ACTION_BLOCK, ACTION_STOP):
        result = decision.block_text + (
            "intent: %s\ncommand: %s" % (key, name))
        if decision.action == ACTION_STOP:
            context.stuck = "stuck: duplicate loop on %s" % name
            result += "\nrun stopped: duplicate loop"
        elif decision_state is not None and key is not None:
            # The block rung: count the blocked attempt so the next
            # one approaches ``stop_at`` (the chat engine's rule).
            decision_state.blocked_count += 1
            context.duplicate_states[key] = decision_state
        return result
    # ``registry_kwargs`` carries the per-run host session identity
    # (``session_id`` — see ``tools_exec.session_identity``), so the
    # browser tools bind a lease owned by this run.
    outcome = execute_tool(name, arguments,
                           **registry_kwargs(context))
    result = outcome.result
    normalized = normalize_tool_result(result)
    if decision_state is None or normalized != decision_state.last_result:
        decision_state = DuplicateState(last_result=normalized)
    else:
        decision_state.same_count += 1
        decision_state.blocked_count = 0
    if key is not None:
        context.duplicate_states[key] = decision_state
    if decision.action == ACTION_WARN:
        result += decision.warning
    return result

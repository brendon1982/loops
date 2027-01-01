"""The subagent runner: one run of a brief, end to end.

Loop-style (NOT chat-turn-style), modelled on the shape of
``ralphman/loop/engine.py`` but with none of its board furniture: no
card status transitions, no PROGRESS.md notes, no loop settings. What
transfers is the structure — an iteration loop, an injected model
client (a callable ``(messages) -> message``), cancel checks between
steps (plus the shared ``tools/`` ``cancel_check`` that kills a
``run_command`` process tree), and per-run token accounting.

What is different from the loop:

* **The run is durable.** Every assistant message and tool result is
  persisted through the chat store's subagent API (run-scoped rows in
  the parent chat's per-chat database). The persisted transcript is
  the state: a restart-resumed run rebuilds its API view from it.
* **Compaction is chat-style, not the loop's in-memory collapse.** The
  run may call ``compact`` (the chat's store-backed spec, offered on
  top of the registry list with its description selected by the
  settings' ``compactMode`` — see :mod:`ralphman.subagent.compaction`);
  the record goes through ``record_subagent_compaction`` and reshapes
  the API view (strip, placeholder, or truncate, per ``compactMode``),
  never the stored transcript.
* **The run ends when the model files ``subagent_report``** (or fails,
  or is cancelled). The report's arguments persist on the run record
  (the ``report`` column) and decide the run status: ``complete`` and
  ``blocked`` reports complete the run (a blocked report is the run
  finishing its contract by explaining why it could not proceed);
  ``failed`` fails it. A run whose model stops WITHOUT filing one is
  failed — that is the tool contract, not an ambiguity.
* **No iteration cap in practice.** ``max_iterations`` is a
  pathological-loop guard with a very high default (users manage run
  duration via cancel); the knob is configurable but never advertised.

The default model client is ``shared.api_router.chat`` dispatched with
the subagent registry's provider-gated tool list (the loop's
``_make_default_chat`` pattern, minus the loop registry).
"""

from __future__ import annotations

import logging
import threading

from ralphman.shared.context_overflow import SUBAGENT_CONTEXT_OVERFLOW_ERROR
from ralphman.shared.context_pressure import NudgeDecision, nudge_text
from ralphman.shared.context_stats import CONTEXT_WINDOW_STATS_TOOL_SPEC
from ralphman.shared.skills import build_skill_listing
from ralphman.shared.normalization import normalize_tool_calls
from ralphman.shared.token_usage import accumulate
from tools.chat_support.compact import compact_spec_for
from tools.chat_support.subagent_registry import tools_for

from .compaction import (
    SubagentRunCancelled,
    build_run_api_view,
    dangling_call_ids,
    make_run_compact_fn,
)
from .prompt import build_subagent_prompt
from .runner_state import (
    STATUS_CANCELLED,
    STATUS_COMPLETE,
    STATUS_FAILED,
    SubagentRunResult,
    _RunContext,
    _append_task_message,
    _cancel,
    _call_model,
    _finish,
    _preflight_overflow,
)
from .settings import SubagentSettings
from .tool_dispatch import COMPACT_TOOL_NAME, REPORT_TOOL_NAME, _execute_calls

# Re-exported for callers that import them from ``runner`` (they live
# in ``runner_state`` now — the per-run wiring and terminal
# transitions, extracted to keep this module cohesive).
__all__ = [
    "STATUS_CANCELLED",
    "STATUS_COMPLETE",
    "STATUS_FAILED",
    "SubagentRunResult",
    "run_subagent",
]

logger = logging.getLogger("ralphman.subagent.runner")

# Tool-name constants the runner handles itself or gates specially
# live in ``tool_dispatch`` (the dispatch module they gate); the
# imports above re-export them for any caller importing from here.


def run_subagent(store, run_id: str, *, workspace=None,
                 settings: SubagentSettings | None = None,
                 cancel_event: threading.Event | None = None,
                 chat=None,
                 shell: list[str] | None = None) -> SubagentRunResult:
    """Run one subagent run to a terminal status.

    ``store`` is the :class:`chats.ChatStore`; ``run_id`` an existing
    run record (the worker creates it before calling). ``workspace`` is
    the directory the tools operate on and the guidance files are read
    from — it MUST be a real directory: the file tools do
    ``workspace / path`` and ``run_command`` spawns with
    ``cwd=str(workspace)``, so ``None`` fails the run. The worker
    resolves the chat's scoped root, falling back to ``paths.ROOT_DIR``.
    ``chat`` is the model client: ``callable(messages) -> message``;
    ``None`` builds the production default.

    The API view is always rehydrated from the persisted transcript +
    compactions (the transcript is the state). An empty transcript is
    the fresh-run signal: the runner seeds the task message (the brief's
    ``## Task`` portion plus the begin line) before the first call; a
    restart-resumed run never has an empty transcript — it was seeded
    before the crash.

    Deliberately raises nothing for run failures (including a broken
    model client): every failure path ends the run as ``failed`` with
    the error recorded — the durable run record is the surface callers
    read. An unknown ``run_id`` raises ``KeyError`` (a caller error,
    not a run failure).
    """
    settings = settings or SubagentSettings()
    if cancel_event is None:
        cancel_event = threading.Event()
    run = store.get_subagent_run(run_id)  # KeyError is a caller error
    # An empty transcript is the fresh-run signal: seed the task turn
    # before the first model call (a resumed run was seeded before the
    # crash and never sees this).
    if not store.list_subagent_messages(run_id):
        _append_task_message(store, run_id, run["brief"])
    from .state import resolve_shell
    shell, shell_kind, _label = resolve_shell(shell, None, None)
    from pathlib import Path
    # The tools dispatch with ``workspace / path`` (a str would raise
    # ``TypeError``): the caller may pass either form.
    workspace = Path(workspace) if workspace is not None else None
    context = _RunContext(
        store=store, run_id=run_id, settings=settings,
        workspace=workspace, cancel_event=cancel_event,
        shell=shell, shell_kind=shell_kind,
        chat=chat if chat is not None else _make_default_chat(settings))
    context.compact_fn = make_run_compact_fn(
        store, run_id, max_chars=settings.compact_summary_max_chars)
    context.nudge = NudgeDecision()

    try:
        while not context.cancelled():
            if context.iterations >= settings.max_iterations:
                return _finish(
                    store, run_id, context, STATUS_FAILED,
                    error="max iterations (%d) reached without "
                          "completion" % settings.max_iterations)
            context.iterations += 1
            outcome = _run_iteration(store, run_id, context) or {}
            status = outcome.get("status")
            if status == "cancelled" or context.cancelled():
                return _cancel(store, run_id, context, outcome)
            if status == "report":
                report = context.report or outcome.get("report") or {}
                run_status = (STATUS_FAILED
                              if str(report.get("status") or "")
                              == "failed" else STATUS_COMPLETE)
                return _finish(store, run_id, context, run_status,
                               report=report)
            if status == "stop":
                error = (outcome.get("error")
                         or "model stopped without filing a report")
                return _finish(store, run_id, context, STATUS_FAILED,
                               error=error)
            # status == "iteration": keep looping.
        return _cancel(store, run_id, context, {})
    except SubagentRunCancelled as exc:
        return _cancel(store, run_id, context,
                       {"interrupted_ids": exc.interrupted_ids})
    except Exception as exc:  # noqa: BLE001 — the run must never raise
        logger.error("subagent run %s failed", run_id, exc_info=True)
        return _finish(store, run_id, context, STATUS_FAILED,
                       error="%s: %s" % (type(exc).__name__, exc))


# -- the iteration loop --------------------------------------------------------


def _run_iteration(store, run_id: str, context: _RunContext) -> dict:
    """One model call plus its tool batch; returns the outcome dict.

    Statuses: ``iteration`` (continue), ``report`` (the model filed
    ``subagent_report``), ``stop`` (the model ended the turn without
    one), ``cancelled`` (a cancel landed mid-batch).

    The system prompt is rebuilt every iteration from the run record's
    brief; the transcript and compactions are re-read every call, so a
    mid-run compaction or a resumed run rebuilds the same API view.
    """
    run = store.get_subagent_run(run_id)
    # The level-1 skills listing for the ``subagent`` consumer
    # (everything off by default): ``None`` until the user enables a
    # skill, so the block costs nothing in the common case.
    skills_listing = build_skill_listing(
        context.settings.skills_resolver_settings(),
        workspace=context.workspace, consumer="subagent")
    system_prompt = build_subagent_prompt(
        run["brief"], workspace=context.workspace,
        settings=context.settings, skills_listing=skills_listing)
    transcript = store.list_subagent_messages(run_id)
    compactions = store.list_subagent_compactions(run_id)
    api_messages = build_run_api_view(transcript, compactions,
                                      system_prompt,
                                      compact_mode=context.settings.compact_mode)

    # Pre-flight context-overflow check (see
    # :mod:`shared.context_overflow`): over budget the run ends failed
    # with the overflow error (the digest carries it) and no model call
    # is made.
    overflow_outcome = _preflight_overflow(run_id, context, api_messages)
    if overflow_outcome is not None:
        return overflow_outcome

    # The context-pressure nudge (the loop's pattern, the chat's
    # persisted-nudge rule): the nudge is a PERSISTED user message —
    # the API view is rebuilt from the transcript every iteration, so
    # an in-memory-only injection would vanish before the next call.
    # ``should_nudge`` suppresses (without consuming) when nothing is
    # compactable, so the transcript check here only feeds the shape.
    if context.nudge.should_nudge(
            api_messages,
            context_window=context.settings.context_window,
            max_tokens=context.settings.max_tokens):
        nudge_message = nudge_text(context.nudge.room_left(
            context.settings.context_window, context.settings.max_tokens))
        store.append_subagent_message(run_id, "user", nudge_message)
        api_messages.append({"role": "user", "content": nudge_message})

    # The model call: pre-flight + reactive overflow catch and the
    # estimate re-anchor live in ``_call_model`` (runner_state).
    message = _call_model(run_id, context, api_messages)
    if message is None:
        return {"status": "stop",
                "error": SUBAGENT_CONTEXT_OVERFLOW_ERROR}
    content = (message.get("content") or "").strip()
    # Snapshot the tool_calls list before normalizing: a chat client
    # may keep appending to the very list it returned, which would make
    # the normalize iteration fail with "list changed size".
    calls = normalize_tool_calls(list(message.get("tool_calls") or []),
                                 context.iterations)
    usage = message.get("usage")
    total = accumulate(context.token_total, usage)
    if total is not None:
        context.token_total = total

    if calls:
        store.append_subagent_message(
            run_id, "assistant", content, tool_calls=calls, usage=usage)
        return _execute_calls(store, run_id, context, calls,
                              api_messages=api_messages)

    if content:
        store.append_subagent_message(run_id, "assistant", content,
                                      usage=usage)
    # A no-tool-calls reply is ALWAYS terminal — whether it carried
    # content or not — because there is nothing to continue: re-calling
    # the model with the same unchanged view would spin. The distinction
    # only colours the error message.
    return {"status": "stop",
            "error": ("model stopped without filing a report"
                      if content else
                      "model returned an empty response without a report")}


def _make_default_chat(settings: SubagentSettings):
    """The production model client (the loop's pattern, subagent list).

    One call per invocation through ``ralphman.shared.api_router.chat`` with
    the settings' base URL/key/model/token cap, dispatched by the
    settings' ``provider``; the tool list is the subagent registry's
    provider-gated list plus the chat-style compact spec (the
    runner's compaction decision — see :mod:`ralphman.subagent.
    compaction`). The offered spec's description is selected by the
    settings' ``compactMode`` (``tools.chat_support.compact.compact_spec_for``), so
    the rules shown to the model match the view the runner applies;
    the spec's summary description carries the settings'
    ``compactSummaryMaxChars`` cap — the same cap the run-scoped
    ``make_run_compact_fn`` enforces — resolved once here; the
    registry's spec is never mutated.
    """
    from ralphman.shared.api_router import chat as api_chat
    from ralphman.shared.provider_capabilities import capabilities_for

    provider_caps = capabilities_for(settings.provider)
    compact_spec = compact_spec_for(
        settings.compact_mode,
        max_chars=settings.compact_summary_max_chars)

    def default_chat(messages: list[dict]) -> dict:
        # The context-stats spec needs no per-call interpolation (no
        # parameters): a plain append, dispatched by the runner's
        # ``_execute_calls`` context-stats branch. The user's
        # Anthropic budget overrides ride through when set; ``None``
        # (no override) omits the kwarg so an injected fake chat never
        # sees an unexpected keyword.
        kwargs = {}
        if settings.anthropic_thinking_budgets is not None:
            kwargs["anthropic_thinking_budgets"] = (
                settings.anthropic_thinking_budgets)
        # Same omission rule for the thinking level: ``None`` (unset —
        # the factory converts the stored "auto") omits the kwarg so
        # an injected fake chat never sees an unexpected keyword.
        if settings.thinking_level is not None:
            kwargs["reasoning_effort"] = settings.thinking_level
        return api_chat(settings.base_url, settings.api_key, settings.model,
                        messages,
                        tools=(tools_for(provider_caps) + [compact_spec,
                                       CONTEXT_WINDOW_STATS_TOOL_SPEC]),
                        max_tokens=settings.max_tokens,
                        provider=settings.provider, **kwargs)

    return default_chat


"""The bounded single-shot agent runner.

Home decision: the runner lives in its own ``ralphman/agent/`` package
rather than inside ``ralphman/loop/``. It is a *sibling* of the loop
engine, not a fork: it shares the loop package's chat client, shell
detection, and cancel-event pattern (via
:func:`ralphman.loop.engine.resolve_shell` and the ``EventSink``
protocol), but it has no promise tags, no duplicate/stuck machinery,
and no PROGRESS.md fallback — a review step runs once, bounded, and
reports. Pipeline runs DO have a progress record: the coordinator
passes a :class:`~ralphman.loop.progress_store.ProgressStore` and the
runner injects its prompt-capped text into every iteration's system
prompt (mirroring ``ralphman/loop/context.py``); standalone runs
without a store keep the minimal prompt.

The coordinator that drives the review pipeline calls
:func:`run_agent` once per pipeline step with the step's system prompt
and caps; the pipeline event sink (:mod:`ralphman.agent.sinks`) carries
the events into board.db.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from shared.context_pressure import NudgeDecision

from tools import consolidation_registry, review_registry
from tools.code.descriptions import supported_languages_text
from tools.nudge import tool_precedence_nudge

from ralphman.loop.progress_store import ProgressStore
from ralphman.loop.state import resolve_shell
from ralphman.loop.settings import Settings
from ralphman.loop.sinks import EventSink

# Re-exported for backwards compatibility: the iteration step loop and
# tool-call executor live in :mod:`ralphman.agent.steps` (mirroring the
# loop package's ``engine.py`` / ``steps.py`` split), but existing
# imports from this module keep working.
from ralphman.agent.steps import (  # noqa: F401
    _chat_accepts_tool_specs,
    _execute_calls,
    _run_iteration,
)

#: Agent run exit statuses. Shaped like ``LoopResult`` so callers treat
#: both uniformly: ``complete`` (the agent finished), ``failed`` (error
#: or caps exhausted), ``stopped`` (user stop).
STATUS_COMPLETE = "complete"
STATUS_FAILED = "failed"
STATUS_STOPPED = "stopped"

#: The compact-tool note for the agent's system prompt (mirrors the
#: loop's ``ralphman/loop/context.py`` note and the chat engine's):
#: appended after the base prompt so the model always knows the
#: compact tool exists, even when the instruction text is
#: user-configured. The agent's variant collapses the run's message
#: list, not one iteration's.
COMPACT_TOOL_NOTE = (
    "A compact tool is available for managing context: when a "
    "context-pressure nudge arrives, or older tool results no longer "
    "matter, call it with a short summary. It replaces older tool "
    "results in this run's message list with your summary while "
    "keeping the most recent ones verbatim."
)


@dataclass
class AgentResult:
    """Outcome of one :func:`run_agent` call.

    Mirrors :class:`ralphman.loop.engine.LoopResult` so callers can
    treat loop runs and agent runs uniformly.
    """

    status: str
    error: str = ""
    iterations: int = 0
    steps: int = 0
    final: str = ""
    #: The run's total token usage: ``completion_tokens`` summed across
    #: every model call (goal T2 — completion-only; prompt tokens are
    #: the running context, re-sent on every call, and are never
    #: summed), or ``None`` when no call reported usage.
    #: Distinct from ``iterations``: this is a token count, never a
    #: step/iteration count.
    tokens: int | None = None


@dataclass
class _AgentState:
    """Mutable per-run bookkeeping shared by the runner helpers."""

    sink: EventSink
    workspace: Path
    settings: Settings
    cancel_event: threading.Event
    shell: list[str]
    shell_kind: str
    shell_label: str
    max_iterations: int
    max_steps: int
    #: Steps taken in the *current* iteration. Reset at the start of
    #: every iteration (see :func:`ralphman.agent.runner.run_agent`) so
    #: ``iteration_finish`` records a per-iteration count, matching the
    #: per-iteration ``step`` numbering in the events table.
    iteration_steps: int = 0
    #: Steps taken across the whole run: the sum of every iteration's
    #: ``iteration_steps``. Reported as ``AgentResult.steps`` (the
    #: pipeline step row's step count); never reset between iterations.
    steps: int = 0
    #: Running token total across every model call in the run: summed
    #: completion tokens only; ``None`` until the
    #: first call reports usage.
    tokens: int | None = None
    #: The raw ``{"prompt_max", "completion"}`` accumulator behind
    #: ``tokens`` (goal T2), kept so the shared helper can fold in the
    #: peak prompt size even though only the completion sum is
    #: reported. ``None`` until the first usable call.
    _token_total: dict | None = None
    #: The run's context-pressure nudge state machine: one instance
    #: per run (the "at most once" guard is once-per-run), fed every
    #: model call's usage by ``_run_iteration`` and reset when the
    #: ``compact`` tool runs. Mirrors the loop engine's contract.
    nudge: NudgeDecision = field(default_factory=NudgeDecision)
    started: float = field(default_factory=time.time)
    #: The run's tool registry wiring (set by :func:`run_agent`): the
    #: dispatch/labelling functions, the tool specs bound into the chat
    #: client, and the ``propose_goal`` context callable (or None).
    execute_tool: object = None
    tool_metadata: object = None
    tool_specs: list = field(default_factory=list)
    proposal_context: object = None
    #: Per-step end-of-iteration progress phase size (steps reserved
    #: at the end of each iteration for updating the progress record).
    #: ``None`` (or 0) disables the phase; the phase only runs when the
    #: run also has a ``progress_store`` (see
    #: :func:`ralphman.agent.steps._run_iteration`).
    progress_steps: int | None = None
    #: The per-feature progress record store (pipeline runs only).
    #: ``None`` keeps the minimal prompt with no progress section.
    progress_store: ProgressStore | None = None
    #: The round the run's progress wiring is scoped to:
    #: ``None`` keeps the no-round (concatenated-view) behaviour.
    progress_round: int | None = None
    #: The host's stable identity for this run (a feature/run
    #: composite built by the coordinator), mapped onto the browser
    #: tools' generic ``session_id`` contract. ``None`` keeps the run
    #: browser-unbound (its browser calls report an error).
    session_id: str | None = None

    def now(self) -> float:
        return time.time()

    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def emit(self, iteration: int, kind: str, step: int | None,
             payload: dict) -> None:
        self.sink.emit(iteration, kind, step, payload, self.now())


def _make_default_chat(settings: Settings, model: str | None = None,
                       tool_specs: list | None = None):
    """Build the production model client bound to the run's settings.

    The returned callable takes only the message list (the ``chat``
    contract used by the runner and by injected test fakes) and makes
    one chat call through the provider-aware resolver
    (:mod:`shared.api_router`). It binds the registry's tool specs
    (``tool_specs``, injected by :func:`run_agent` from the run's
    registry; defaults to the review registry's core tools) and the
    model override (a pipeline step may pin its own model).
    """
    from shared import api_router

    specs = tool_specs if tool_specs is not None else review_registry.TOOLS

    def default_chat(messages: list[dict]) -> dict:
        return api_router.chat(settings.base_url, settings.api_key,
                               model or settings.model, messages,
                               tools=specs, max_tokens=settings.max_tokens,
                               provider=settings.provider)

    return default_chat


def run_agent(
    goal_text: str,
    instructions: str,
    sink: EventSink,
    settings: Settings | None = None,
    cancel_event: threading.Event | None = None,
    *,
    workspace: Path | str | None = None,
    chat=None,
    shell: list[str] | None = None,
    shell_kind: str | None = None,
    shell_label: str | None = None,
    max_iterations: int | None = None,
    max_steps: int | None = None,
    progress_steps: int | None = None,
    model: str | None = None,
    registry=None,
    proposal_context=None,
    progress_store: ProgressStore | None = None,
    progress_round: int | None = None,
    session_id: str | None = None,
) -> AgentResult:
    """Run one bounded agent session until completion, failure, or stop.

    ``goal_text`` is the task the agent works on; ``instructions`` is
    the system prompt (a review step's ``systemPrompt``). ``sink``
    receives every event; ``settings`` carries the shared knobs
    (timeouts, output caps); ``cancel_event`` is checked between steps
    and polled during tool subprocesses — when set, the run stops and
    returns status ``stopped``.

    ``max_iterations`` / ``max_steps`` bound the run (from the step
    config); when ``None`` they fall back to ``settings.max_iterations``
    / ``settings.max_steps``. ``model`` overrides the settings model for
    this run (a pipeline step may pin its own).

    ``chat`` is the model client: a callable taking the message list and
    returning one assistant message dict (``content``, ``tool_calls``).
    Defaults to the real OpenAI-compatible client bound to the run's
    registry. ``shell``/``shell_kind``/``shell_label`` default to the
    host shell detection (shared with the loop engine).

    ``registry`` selects the tool registry the run executes against
    (default: :mod:`tools.review_registry`; the consolidation stage of
    a pipeline run passes :mod:`tools.consolidation_registry`). The
    registry's tool specs are bound into the default chat client; a
    custom ``chat`` that accepts a ``tool_specs`` keyword receives them
    too. ``proposal_context`` (optional) is the zero-argument callable
    the ``propose_goal`` tool resolves its ``(feature_id, run_id)``
    binding through (wired by the coordinator).

    ``progress_store`` (optional) is the per-feature
    :class:`~ralphman.loop.progress_store.ProgressStore` the run's
    progress record lives in (the coordinator opens one per pipeline
    round): every iteration's system prompt carries the record's
    prompt-capped text under ``## Progress record``, and the
    ``progress_update`` tool executes against the store. ``None``
    (standalone runs, tests) keeps the minimal prompt with no progress
    section. ``progress_round`` (optional, from the coordinator) scopes
    the run's progress wiring to one round's row: the prompt-capped
    read and the ``progress_update`` tool's write both target that
    round only. ``None`` keeps the no-round
    (concatenated-view) behaviour.

    ``session_id`` (optional, from the coordinator) is the run's host
    identity for the browser tools' generic session contract: the
    coordinator derives a feature/run composite (e.g.
    ``"feature:<id>:run:<n>"``) so concurrent review steps against the
    same feature never collide on one lease. ``None`` leaves the run
    browser-unbound (browser calls report an error).

    ``progress_steps`` (optional, from the step config) reserves the
    last N steps of each iteration as a dedicated end-of-iteration
    progress phase (mirroring the loop engine): the phase message is
    appended, a ``progress_phase`` event is emitted, and a text reply
    during the phase does not complete the run. ``None``/0 — or a run
    without a ``progress_store`` — disables the phase entirely, keeping
    today's behaviour. The record is model-written only: the engine
    writes no diagnostic notes for pipeline runs (no stuck ladder here).

    Unlike the loop engine there are no promise tags and no
    stuck/duplicate machinery: the run completes when the model replies
    with text and no tool calls, fails on an error or when the caps are
    exhausted, and stops on cancellation.
    """
    workspace = Path(workspace) if workspace is not None else Path.cwd()
    if not workspace.is_dir():
        raise ValueError(f"workspace is not a directory: {workspace}")
    settings = settings or Settings()
    if cancel_event is None:
        cancel_event = threading.Event()
    if registry is None:
        registry = review_registry
    shell, shell_kind, shell_label = resolve_shell(shell, shell_kind,
                                                   shell_label)
    state = _AgentState(
        sink=sink,
        workspace=workspace,
        settings=settings,
        cancel_event=cancel_event,
        shell=shell,
        shell_kind=shell_kind,
        shell_label=shell_label,
        max_iterations=max(1, max_iterations
                           if max_iterations is not None
                           else settings.max_iterations),
        max_steps=max(1, max_steps if max_steps is not None
                      else settings.max_steps),
        progress_steps=progress_steps,
        progress_store=progress_store,
        progress_round=progress_round,
        session_id=session_id,
        execute_tool=registry.execute_tool,
        tool_metadata=registry.tool_metadata,
        tool_specs=list(registry.TOOLS),
        proposal_context=proposal_context,
    )

    if chat is None:
        chat = _make_default_chat(settings, model=model,
                                  tool_specs=state.tool_specs)

    iteration = 0
    try:
        while iteration < state.max_iterations:
            iteration += 1
            # Per-iteration step count: the count recorded for the
            # iteration is that iteration's own steps, not the run-wide
            # total (the events table numbers steps per iteration too).
            state.iteration_steps = 0
            state.sink.iteration_start(iteration, state.now())
            state.emit(iteration, "iteration_start", None, {
                "model": model or settings.model,
                "shell": state.shell_label,
            })

            # The progress record is read fresh every iteration: the
            # record may have been updated by this run's own
            # ``progress_update`` calls since the last prompt.
            progress_text = (
                state.progress_store.read_for_prompt(
                    limit=state.settings.progress_limit,
                    round=state.progress_round)
                if state.progress_store is not None else None
            )
            system_prompt = _build_system_prompt(
                goal_text, instructions, state.shell_label,
                progress_text=progress_text, registry=registry)
            state.emit(iteration, "system_prompt", None, {
                "content": system_prompt,
            })

            outcome = _run_iteration(state, iteration, system_prompt, chat,
                                     nudge=state.nudge)

            status = outcome["status"]

            # Cancellation wins over everything: a stop is reported even
            # if the iteration happened to finish in the same moment.
            if state.cancelled() or status == "stopped":
                state.sink.iteration_finish(
                    iteration, "stopped", state.now(),
                    steps=state.iteration_steps,
                )
                return _stopped(state, iteration)

            state.sink.iteration_finish(
                iteration, status, state.now(),
                steps=state.iteration_steps,
            )

            if status == "complete":
                state.emit(iteration, "complete", None,
                           {"content": outcome.get("final", "")})
                return AgentResult(
                    STATUS_COMPLETE, iterations=iteration,
                    steps=state.steps, final=outcome.get("final", ""),
                    tokens=state.tokens)
            if status == "empty":
                state.emit(iteration, "error", None,
                           {"error": "empty model response"})
                return AgentResult(
                    STATUS_FAILED, error="empty model response",
                    iterations=iteration, steps=state.steps,
                    tokens=state.tokens)
            state.emit(iteration, "iteration_end", None,
                       {"status": status})
    except Exception as exc:  # noqa: BLE001 — the runner must never raise
        state.emit(0, "error", None, {"error": f"{type(exc).__name__}: {exc}"})
        return AgentResult(
            STATUS_FAILED, error=f"{type(exc).__name__}: {exc}",
            iterations=iteration, steps=state.steps, tokens=state.tokens)

    state.emit(0, "max_iterations", None,
               {"max_iterations": state.max_iterations})
    return AgentResult(
        STATUS_FAILED,
        error=f"max iterations ({state.max_iterations}) reached "
              "without completion",
        iterations=iteration, steps=state.steps, tokens=state.tokens,
    )


def _build_system_prompt(goal_text: str, instructions: str,
                         shell_label: str,
                         progress_text: str | None = None,
                         registry=None) -> str:
    """The agent's system prompt: instructions + goal + shell context.

    Deliberately minimal — no promise-tag contract: the runner is a
    bounded single-shot worker, not the loop. ``progress_text``
    (optional) is the prompt-capped progress record text (already
    capped by ``ProgressStore.read_for_prompt``); when present a
    ``## Progress record`` section is injected (mirroring
    ``ralphman/loop/context.py``'s builder). Pipeline runs pass it;
    standalone runs without a store do not.

    ``registry`` (optional) is the run's tool registry; when given, the
    tool-precedence nudge is generated from its actual tool specs and
    appended after the instructions text (review/consolidation runs get
    the read-only variant automatically, since their registries carry
    only the read-only code tools).
    """
    nudge = ""
    if registry is not None:
        nudge = tool_precedence_nudge(registry.TOOLS,
                                      supported_languages_text())
    instructions_text = (
        f"{instructions}\n\n{nudge}" if nudge else f"{instructions}\n\n")
    parts = [
        f"{instructions_text}"
        f"## Goal\n\n{goal_text}\n\n",
        # The compact-tool note rides on every system prompt too (same
        # append pattern as the loop's), so the model always knows the
        # compact tool exists.
        COMPACT_TOOL_NOTE,
        f"## Environment\n\n"
        f"- Workspace: the current working directory.\n"
        f"- Shell: {shell_label}\n"
        f"- Use the tools for every action. When the goal is fully "
        f"achieved and verified, reply with your final report as plain "
        f"text (no tool calls).",
    ]
    if progress_text is not None:
        parts.append(
            f"## Progress record\n\n"
            f"{progress_text.strip()}\n\n"
            f"Update the record with the progress_update tool as you "
            f"make progress.")
    return "\n".join(parts)


def _stopped(state: _AgentState, iteration: int) -> AgentResult:
    """Emit the stop events and build the stopped result."""
    state.emit(iteration, "stopped", None, {"reason": "cancel requested"})
    return AgentResult(STATUS_STOPPED, iterations=iteration,
                       steps=state.steps, tokens=state.tokens)

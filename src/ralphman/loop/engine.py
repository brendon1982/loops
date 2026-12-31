"""The v2 loop engine: iterations, tool execution, and event emission.

Modelled on ``ralph/main.py`` + ``ralph/iteration.py`` but restructured:

* no filesystem logging — every event goes to an :class:`~ralphman.loop.sinks.EventSink`;
* the model client is injected (a callable ``(messages) -> message``), so
  tests run against a fake client with no network;
* cancellation is a ``threading.Event`` checked between steps and polled
  while a ``run_command`` subprocess is in flight (via the shared
  ``tools/`` ``cancel_check`` hook), so a stop terminates the child
  process tree and the run returns status ``stopped``.

Ownership: normalisation, prompt helpers, and constants come from the
shared canonical modules under ``shared/``; only the loop-specific pieces
(the system-prompt builder, the PROGRESS.md file fallbacks, the progress
store, the sinks) live under ``ralphman/loop/``. The v1 loop is a frozen
disaster-recovery loop and keeps its own copies.

This module is the run-level orchestrator (:func:`run_loop`); the
per-run bookkeeping lives in :mod:`ralphman.loop.state`, the iteration
step loop and tool-call handling in :mod:`ralphman.loop.steps`, and the
blocked progress notes in :mod:`ralphman.loop.notes`.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from pathlib import Path

from .context import build_system_prompt
from .progress_store import ProgressStore
from .settings import Settings
from .sinks import EventSink
from tools.feature_board.loop_registry_v2 import execute_tool

from .state import _RunState, resolve_shell
from .steps import run_iteration

#: Loop exit statuses. ``complete`` moves the card to done; ``failed``
#: (error, max iterations, blocked) and ``stopped`` (user stop) move it
#: to failed, per the scheduler lifecycle contract.
STATUS_COMPLETE = "complete"
STATUS_FAILED = "failed"
STATUS_STOPPED = "stopped"

logger = logging.getLogger(__name__)


@dataclass
class LoopResult:
    """Outcome of one :func:`run_loop` call."""

    status: str
    error: str = ""
    iterations: int = 0
    final: str = ""


def _attach_shell_state(chat, state) -> None:
    """Hand the default chat client the run state it needs.

    The default chat derives the shell-aware ``run_command``
    description from the resolved shell triple on every model call.
    An injected test fake carries no ``attach_shell_state`` hook and is
    left alone.
    """
    hook = getattr(chat, "attach_shell_state", None)
    if isinstance(hook, dict):
        hook["state"] = state


def _make_default_chat(settings: Settings):
    """Build the production model client bound to ``settings``.

    The returned callable takes only the message list (the ``chat``
    contract used by the loop and by injected test fakes) and makes one
    chat call with the settings' base URL, key, model, and token cap,
    dispatched by the settings' ``provider`` value. The tool list is
    computed per call from the provider's capabilities
    (``shared.provider_capabilities`` + ``tools_for``) and, when
    ``state`` is attached by :func:`run_loop`, the shell-aware
    ``run_command`` description for the shell triple the run actually
    executes with (``tools.file_tools.shell_aware_tools``) — so a provider that
    accepts images in tool results sees the ``read_image`` slot and the
    ``run_command`` description always names the run's shell.
    """
    from .api import chat
    from ralphman.shared.context_stats import CONTEXT_WINDOW_STATS_TOOL_SPEC
    from ralphman.shared.provider_capabilities import capabilities_for
    from tools.chat_support.compact import LOOP_TOOL_NAME, loop_compact_spec_for
    from tools.feature_board.loop_registry_v2 import tools_for
    from tools.file_tools.shell_aware_tools import shell_aware_specs

    provider_caps = capabilities_for(settings.provider)

    def default_chat(messages: list[dict]) -> dict:
        loop_tools = tools_for(provider_caps)
        # The compact spec ships per turn with the configured summary
        # cap interpolated, so the description and the enforcement
        # (steps.py passes the same setting) can never disagree.
        loop_tools = [loop_compact_spec_for(
                          settings.compact_summary_max_chars)
                      if spec.get("function", {}).get("name") ==
                      LOOP_TOOL_NAME else spec
                      for spec in loop_tools]
        # The context-stats spec needs no per-turn interpolation (no
        # parameters): a plain append, dispatched by
        # ``ralphman.loop.tool_calls.execute_calls``.
        loop_tools = loop_tools + [CONTEXT_WINDOW_STATS_TOOL_SPEC]
        state = default_chat.attach_shell_state.get("state")
        if state is not None:
            loop_tools = shell_aware_specs(
                loop_tools, state.shell, state.shell_kind,
                state.shell_label)
        # The user's Anthropic budget overrides ride through when set
        # on the settings object; ``None`` (no override) omits the
        # kwarg so an injected fake chat never sees an unexpected
        # keyword.
        kwargs = {}
        if settings.anthropic_thinking_budgets is not None:
            kwargs["anthropic_thinking_budgets"] = (
                settings.anthropic_thinking_budgets)
        # Same omission rule for the thinking level: ``None`` (unset —
        # the builder converts the stored "auto") omits the kwarg so
        # an injected fake chat never sees an unexpected keyword.
        if settings.thinking_level is not None:
            kwargs["reasoning_effort"] = settings.thinking_level
        return chat(settings.base_url, settings.api_key, settings.model,
                    messages, tools=loop_tools, max_tokens=settings.max_tokens,
                    provider=settings.provider, **kwargs)

    default_chat.attach_shell_state = {}
    return default_chat


def run_loop(
    goal_text: str,
    workspace: Path | str,
    sink: EventSink,
    settings: Settings | None = None,
    cancel_event: threading.Event | None = None,
    *,
    force_progress_event: threading.Event | None = None,
    chat=None,
    shell: list[str] | None = None,
    shell_kind: str | None = None,
    shell_label: str | None = None,
    instructions: str | None = None,
    progress_store: ProgressStore | None = None,
    comments_provider=None,
    session_id: str | None = None,
    worktree: bool = False,
) -> LoopResult:
    """Run the loop until completion, failure, or cancellation.

    ``goal_text`` overrides the workspace's GOAL.md for this run.
    ``sink`` receives every event; ``settings`` carries the knobs
    (defaults in :class:`~ralphman.loop.settings.Settings`). ``cancel_event`` is
    checked between steps and polled during tool subprocesses; when set,
    the run stops and returns status ``stopped``.

    ``force_progress_event`` is the per-run out-of-band signal that ends
    the current work phase at the next step boundary and runs the
    dedicated end-of-iteration progress report (see
    :mod:`ralphman.loop.steps`). It is observed at step boundaries only;
    it never kills in-flight tool subprocesses. Defaults to a fresh
    ``threading.Event`` (same pattern as ``cancel_event``).

    ``chat`` is the model client: a callable taking the message list and
    returning one assistant message dict (``content``, ``tool_calls``).
    Defaults to the real OpenAI-compatible client from ``ralphman.loop.api``.
    ``shell``/``shell_kind``/``shell_label`` default to the host shell
    detection from ``tools.file_tools.run_command``.

    ``instructions`` is the loop's instruction text (the system-prompt
    base): the scheduler resolves it from the workspace DB / global
    settings / default. When empty or None, the v2 default prompt text
    (:data:`shared.prompts.DEFAULT_PROMPT`) is used. The v2 path never
    reads ``PROMPT.md``.

    ``worktree`` marks a feature-worktree run (the scheduler decides
    from the card's feature row): the system prompt then carries the
    worktree clause (commit locally, never merge or push) on top of the
    instruction text.

    ``progress_store`` (optional, goal C) is the :class:`ProgressStore`
    the loop's progress record lives in: the system prompt's progress
    section comes from ``progress_store.read_for_prompt()``, blocked
    diagnostics go through ``progress_store.append_note()``, and the
    ``progress_update`` tool executes against the store. When ``None``
    (standalone CLI use, tests), the file-based ``PROGRESS.md`` fallback
    is kept.

    ``comments_provider`` (optional) is a callable returning the list of
    user comments (dicts with ``text`` and ``created``) to inject into
    the system prompt. It is called at the top of every iteration, so
    comments added mid-run reach the *next* iteration's prompt, never
    the currently-running one. A failing provider is logged and treated
    as "no comments" — it must never kill the run.
    """
    workspace = Path(workspace)
    if not workspace.is_dir():
        raise ValueError(f"workspace is not a directory: {workspace}")
    settings = settings or Settings()
    if cancel_event is None:
        cancel_event = threading.Event()
    if force_progress_event is None:
        force_progress_event = threading.Event()
    shell, shell_kind, shell_label = resolve_shell(shell, shell_kind,
                                                   shell_label)
    if chat is None:
        chat = _make_default_chat(settings)

    state = _RunState(
        sink=sink,
        workspace=workspace,
        settings=settings,
        cancel_event=cancel_event,
        force_progress_event=force_progress_event,
        shell=shell,
        shell_kind=shell_kind,
        shell_label=shell_label,
        progress_store=progress_store,
        session_id=session_id,
    )

    goal_path = workspace / "GOAL.md"
    progress_path = workspace / "PROGRESS.md"

    iteration = 0
    try:
        while iteration < settings.max_iterations:
            iteration += 1
            # Per-iteration counters: the step count recorded for the
            # iteration must be that iteration's own steps, not the
            # run-wide total (the events table numbers steps per
            # iteration too).
            state.iteration_steps = 0
            state.iteration_tokens = None
            state._token_total = None
            state.sink.iteration_start(state.run_id, iteration,
                                       state.now())
            state.emit(iteration, "iteration_start", None, {
                "model": settings.model,
                "shell": state.shell_label,
            })

            # The default chat client derives the shell-aware
            # ``run_command`` description from the run's resolved shell
            # triple (``tools.file_tools.shell_aware_tools``); attach the state so
            # each model call builds its tool list with the shell the
            # run executes with.
            _attach_shell_state(chat, state)

            # Fetch the user comments for this iteration (the prompt is
            # rebuilt every iteration, so mid-run comments land in the
            # next iteration's prompt). A failing provider is a
            # best-effort fallback: log and continue with no comments.
            comments: list[dict] = []
            if comments_provider is not None:
                try:
                    comments = comments_provider() or []
                except Exception:  # noqa: BLE001
                    logger.debug(
                        "comments_provider failed; injecting no "
                        "comments: workspace=%s run_id=%s",
                        workspace, state.run_id, exc_info=True)

            system_prompt = build_system_prompt(
                workspace, goal_path, progress_path,
                goal_text, instructions,
                progress_text=state.progress_text(progress_path),
                prompt_files=settings.prompt_files,
                prompt_file_limit=settings.prompt_file_limit,
                project_guidance_hint=settings.project_guidance_hint,
                iteration=iteration,
                started=state.started,
                now=state.now(),
                comments=comments,
                worktree=worktree,
                skills=settings.skills,
                skills_dir=settings.skills_dir,
            )
            state.emit(iteration, "system_prompt", None, {
                "content": system_prompt,
            })

            outcome = run_iteration(state, iteration, system_prompt, chat)
            status = outcome["status"]

            # Cancellation wins over everything: a stop is reported even
            # if the iteration happened to finish in the same moment.
            if state.cancelled() or status == "stopped":
                state.sink.iteration_finish(
                    state.run_id, iteration, "stopped", state.now(),
                    steps=state.iteration_steps,
                    tokens=state.iteration_tokens,
                )
                return _stopped(state, iteration)

            state.sink.iteration_finish(
                state.run_id, iteration, status, state.now(),
                steps=state.iteration_steps,
                tokens=state.iteration_tokens,
            )

            if status == "complete":
                state.emit(iteration, "complete", None,
                           {"content": outcome.get("final", "")})
                return LoopResult(STATUS_COMPLETE, iterations=iteration,
                                  final=outcome.get("final", ""))
            if status == "blocked":
                state.emit(iteration, "blocked", None,
                           {"content": outcome.get("final", "")})
                return LoopResult(
                    STATUS_FAILED,
                    error="blocked: see the progress record",
                    iterations=iteration,
                    final=outcome.get("final", ""),
                )
            if status == "context_exhausted":
                # The context recovery ladder ran out of checkpoints:
                # no request could be sent without crossing the window.
                # The failure is legible (the event log and the error
                # name the condition) rather than an escaped exception.
                return LoopResult(
                    STATUS_FAILED,
                    error=outcome.get("error", "context budget exhausted"),
                    iterations=iteration,
                )
            state.emit(iteration, "iteration_end", None,
                       {"status": status})

            if iteration < settings.max_iterations and settings.interval > 0:
                if cancel_event.wait(settings.interval):
                    return _stopped(state, iteration)
    except Exception as exc:  # noqa: BLE001 — the engine must never raise
        # The run must not raise, but the failure must not be silent
        # either: the event payload carries only the message string, so
        # without this log record the traceback (and the server log) says
        # nothing about where the failure came from.
        logger.error(
            "loop run failed: workspace=%s run_id=%s iteration=%d",
            workspace, state.run_id, iteration, exc_info=True)
        # Every iteration row the run opened must end with a terminal
        # status — including on error paths. ``iteration`` is the
        # number of the iteration the failure happened in (or of the
        # iteration in flight), so its row is finished with the same
        # "failed" status the result carries. The finish is
        # best-effort: when the sink write is the failing operation it
        # must not replace the real failure.
        if iteration >= 1:
            try:
                state.sink.iteration_finish(
                    state.run_id, iteration, STATUS_FAILED, state.now(),
                    steps=state.iteration_steps,
                    tokens=state.iteration_tokens,
                )
            except Exception:  # noqa: BLE001
                logger.debug(
                    "iteration_finish failed on the error path: "
                    "run_id=%s iteration=%d",
                    state.run_id, iteration, exc_info=True)
        # The error event is attributed to the iteration the failure
        # happened in (0 only when the failure struck before the first
        # iteration began — then no iteration row exists). Reporting
        # the failure must never fail on top of it: when the sink is
        # the broken component, the failed result is still returned.
        try:
            state.emit(iteration, "error", None,
                       {"error": f"{type(exc).__name__}: {exc}"})
        except Exception:  # noqa: BLE001
            logger.debug(
                "error event emit failed: run_id=%s iteration=%d",
                state.run_id, iteration, exc_info=True)
        return LoopResult(STATUS_FAILED,
                          error=f"{type(exc).__name__}: {exc}",
                          iterations=iteration)

    state.emit(0, "max_iterations", None,
               {"max_iterations": settings.max_iterations})
    return LoopResult(
        STATUS_FAILED,
        error=f"max iterations ({settings.max_iterations}) reached "
              "without completion",
        iterations=iteration,
    )


def _stopped(state: _RunState, iteration: int) -> LoopResult:
    """Emit the stop events and build the stopped result."""
    state.emit(iteration, "stopped", None, {"reason": "cancel requested"})
    return LoopResult(STATUS_STOPPED, iterations=iteration)

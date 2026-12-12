"""The bounded single-shot agent runner.

Home decision: the runner lives in its own ``ralphman/agent/`` package
rather than inside ``ralphman/loop/``. It is a *sibling* of the loop
engine, not a fork: it shares the loop package's chat client, shell
detection, and cancel-event pattern (via
:func:`ralphman.loop.engine.resolve_shell` and the ``EventSink``
protocol), but it has no promise tags, no progress record, no
duplicate/stuck machinery, and no PROGRESS.md fallback — a review step
runs once, bounded, and reports.

The coordinator that drives the review pipeline calls
:func:`run_agent` once per pipeline step with the step's system prompt
and caps; the pipeline event sink (:mod:`ralphman.agent.sinks`) carries
the events into board.db.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from shared.normalization import normalize_tool_calls, normalize_tool_result
from shared.token_usage import accumulate
from tools import consolidation_registry, review_registry

from ralphman.loop.state import resolve_shell
from ralphman.loop.settings import Settings
from ralphman.loop.sinks import EventSink

#: Agent run exit statuses. Shaped like ``LoopResult`` so callers treat
#: both uniformly: ``complete`` (the agent finished), ``failed`` (error
#: or caps exhausted), ``stopped`` (user stop).
STATUS_COMPLETE = "complete"
STATUS_FAILED = "failed"
STATUS_STOPPED = "stopped"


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
    #: ``None`` means no progress phase; the phase logic itself is a
    #: later goal — the runner currently ignores this value.
    progress_steps: int | None = None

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
    one OpenAI-compatible chat call through the shared client. It binds
    the registry's tool specs (``tool_specs``, injected by
    :func:`run_agent` from the run's registry; defaults to the review
    registry's core tools) and the model override (a pipeline step may
    pin its own model).
    """
    from shared.api_client import chat

    specs = tool_specs if tool_specs is not None else review_registry.TOOLS

    def default_chat(messages: list[dict]) -> dict:
        return chat(settings.base_url, settings.api_key,
                    model or settings.model, messages, tools=specs,
                    max_tokens=settings.max_tokens)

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

    Unlike the loop engine there are no promise tags, no progress
    record, and no stuck/duplicate machinery: the run completes when the
    model replies with text and no tool calls, fails on an error or when
    the caps are exhausted, and stops on cancellation.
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
            state.sink.iteration_start(iteration, state.now())
            state.emit(iteration, "iteration_start", None, {
                "model": model or settings.model,
                "shell": state.shell_label,
            })

            system_prompt = _build_system_prompt(
                goal_text, instructions, state.shell_label)
            state.emit(iteration, "system_prompt", None, {
                "content": system_prompt,
            })

            outcome = _run_iteration(state, iteration, system_prompt, chat)

            status = outcome["status"]

            # Cancellation wins over everything: a stop is reported even
            # if the iteration happened to finish in the same moment.
            if state.cancelled() or status == "stopped":
                state.sink.iteration_finish(
                    iteration, "stopped", state.now(), steps=state.steps,
                )
                return _stopped(state, iteration)

            state.sink.iteration_finish(
                iteration, status, state.now(), steps=state.steps,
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


def _chat_accepts_tool_specs(chat) -> bool:
    """True when the chat client accepts a ``tool_specs`` keyword.

    The production client binds the registry's tool specs per call (the
    consolidation run needs the consolidation registry's specs); fake
    test clients take only the message list, so the runner adapts.
    """
    import inspect

    try:
        signature = inspect.signature(chat)
    except (TypeError, ValueError):
        return False
    return "tool_specs" in signature.parameters


def _build_system_prompt(goal_text: str, instructions: str,
                         shell_label: str) -> str:
    """The agent's system prompt: instructions + goal + shell context.

    Deliberately minimal — no progress section, no promise-tag contract:
    the runner is a bounded single-shot worker, not the loop.
    """
    return (
        f"{instructions}\n\n"
        f"## Goal\n\n{goal_text}\n\n"
        f"## Environment\n\n"
        f"- Workspace: the current working directory.\n"
        f"- Shell: {shell_label}\n"
        f"- Use the tools for every action. When the goal is fully "
        f"achieved and verified, reply with your final report as plain "
        f"text (no tool calls)."
    )


def _stopped(state: _AgentState, iteration: int) -> AgentResult:
    """Emit the stop events and build the stopped result."""
    state.emit(iteration, "stopped", None, {"reason": "cancel requested"})
    return AgentResult(STATUS_STOPPED, iterations=iteration,
                       steps=state.steps, tokens=state.tokens)


def _run_iteration(state: _AgentState, iteration: int, system_prompt: str,
                   chat) -> dict:
    """Run one iteration; returns a dict with ``status`` and details.

    Statuses: ``complete`` (text reply, no tool calls), ``stopped``
    (cancelled), ``empty`` (blank reply), ``step_limit`` (the step cap
    was exhausted).
    """
    settings = state.settings
    messages: list[dict] = [
        {"role": "system", "content": system_prompt},
        {
            "role": "user",
            "content": (
                "Begin. Inspect the current workspace, then work toward "
                "the goal. Use the tools for every action."
            ),
        },
    ]

    # The production client binds the registry's tool specs per call;
    # fake test clients take only the message list, so the runner adapts.
    chat_kwargs = {}
    if _chat_accepts_tool_specs(chat):
        chat_kwargs["tool_specs"] = state.tool_specs

    for step in range(1, state.max_steps + 1):
        if state.cancelled():
            return {"status": "stopped"}
        state.steps += 1

        message = chat(messages, **chat_kwargs)
        content = (message.get("content") or "").strip()
        calls = normalize_tool_calls(message.get("tool_calls") or [], step)

        usage = message.get("usage")
        state.emit(iteration, "model_message", step, {
            "content": content,
            "tool_calls": calls,
            "usage": usage,
        })

        # Accumulate the run's token total (goal T2): completion tokens
        # only — prompt tokens are the running context, re-sent on every
        # call, and are never summed. Calls whose usage is missing or
        # malformed are skipped.
        total = accumulate(state._token_total, usage)
        if total is not None:
            state._token_total = total
            state.tokens = total["completion"]

        if calls:
            messages.append({
                "role": "assistant",
                "content": content or None,
                "tool_calls": calls,
            })
            _execute_calls(state, iteration, step, messages, calls)
            continue

        if content:
            return {"status": "complete", "final": content}

        state.emit(iteration, "empty_response", step, {})
        return {"status": "empty", "final": ""}

    state.emit(iteration, "step_limit", None,
               {"max_steps": state.max_steps})
    return {"status": "step_limit", "final": ""}


def _execute_calls(state: _AgentState, iteration: int, step: int,
                   messages: list[dict], calls: list[dict]) -> None:
    """Execute one assistant turn's tool calls, appending tool results."""
    for call in calls:
        if state.cancelled():
            return
        call_id = call["id"]
        name = call["function"]["name"]
        raw_arguments = call["function"]["arguments"]

        try:
            arguments = json.loads(raw_arguments or "{}")
            if not isinstance(arguments, dict):
                raise ValueError("arguments must be a JSON object")
            command = state.tool_metadata(name, arguments).get(
                "label", name)
        except (json.JSONDecodeError, ValueError) as exc:
            result = f"error: tool arguments are not valid JSON: {exc}"
            exit_code = None
            elapsed = 0.0
            timed_out = False
            command = ""
        else:
            state.emit(iteration, "tool_call", step, {
                "call_id": call_id,
                "name": name,
                "command": command,
                "arguments": arguments,
            })
            outcome = state.execute_tool(
                name,
                arguments,
                workspace=state.workspace,
                shell=state.shell,
                shell_kind=state.shell_kind,
                timeout=state.settings.command_timeout,
                max_output=state.settings.max_output,
                cancel_check=state.cancelled,
                poll_interval=state.settings.poll_interval,
                kill_grace_timeout=state.settings.kill_grace_timeout,
                taskkill_timeout=state.settings.taskkill_timeout,
                max_write_size=state.settings.max_write_size,
                max_hunks=state.settings.max_edit_hunks,
                search_skip_dirs=state.settings.search_skip_dirs,
                search_context_lines=state.settings.search_context_lines,
                search_max_matches=state.settings.search_max_matches,
                search_line_max_chars=state.settings.search_line_max_chars,
                code_tools_enabled=state.settings.code_tools_enabled,
                code_outline_max_file_size=(
                    state.settings.code_tools_max_file_size),
                code_outline_max_entries=(
                    state.settings.code_outline_max_entries),
                code_find_def_max_results=(
                    state.settings.code_find_def_max_results),
                code_find_def_max_bytes=(
                    state.settings.code_find_def_max_bytes),
                code_find_node_max_results=(
                    state.settings.code_find_node_max_results),
                code_edit_node_max_replacement_lines=(
                    state.settings.code_edit_node_max_replacements),
                code_dry_run_default=(
                    state.settings.code_tools_dry_run_default),
                code_workspace_languages=(
                    state.settings.code_workspace_languages),
                board_path=state.settings.board_path,
                proposal_context=state.proposal_context,
            )
            result = outcome.result
            exit_code = outcome.exit_code
            elapsed = outcome.duration_s
            timed_out = outcome.timed_out
            state.emit(iteration, "tool_result", step, {
                "call_id": call_id,
                "name": name,
                "command": command,
                "exit_code": exit_code,
                "duration_s": round(elapsed, 3),
                "timed_out": timed_out,
                "result": result,
            })

        messages.append({
            "role": "tool",
            "tool_call_id": call_id,
            "content": result,
        })

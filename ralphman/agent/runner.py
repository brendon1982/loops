"""The bounded single-shot agent runner (goal 13).

Home decision: the runner lives in its own ``ralphman/agent/`` package
rather than inside ``ralphman/loop/``. It is a *sibling* of the loop
engine, not a fork: it shares the loop package's chat client, shell
detection, and cancel-event pattern (via
:func:`ralphman.loop.engine.resolve_shell` and the ``EventSink``
protocol), but it has no promise tags, no progress record, no
duplicate/stuck machinery, and no PROGRESS.md fallback — a review step
runs once, bounded, and reports.

The coordinator that drives the review pipeline (goal 14) calls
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
from tools.review_registry import execute_tool, tool_metadata

from ralphman.loop.engine import resolve_shell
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
    started: float = field(default_factory=time.time)

    def now(self) -> float:
        return time.time()

    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def emit(self, iteration: int, kind: str, step: int | None,
             payload: dict) -> None:
        self.sink.emit(iteration, kind, step, payload, self.now())


def _default_chat(messages: list[dict], settings: Settings,
                  model: str | None = None) -> dict:
    """Production model client: one OpenAI-compatible chat call.

    Binds the review registry's tool specs (core tools only) into the
    shared OpenAI-compatible client. ``model`` overrides the settings
    model (a pipeline step may pin its own model).
    """
    from shared.api_client import chat
    from tools.review_registry import TOOLS

    return chat(settings.base_url, settings.api_key,
                model or settings.model, messages, tools=TOOLS,
                max_tokens=settings.max_tokens)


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
    model: str | None = None,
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
    Defaults to the real OpenAI-compatible client bound to the review
    registry. ``shell``/``shell_kind``/``shell_label`` default to the
    host shell detection (shared with the loop engine).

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
    if chat is None:
        chat = _default_chat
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
    )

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
                    steps=state.steps, final=outcome.get("final", ""))
            if status == "empty":
                state.emit(iteration, "error", None,
                           {"error": "empty model response"})
                return AgentResult(
                    STATUS_FAILED, error="empty model response",
                    iterations=iteration, steps=state.steps)
            state.emit(iteration, "iteration_end", None,
                       {"status": status})
    except Exception as exc:  # noqa: BLE001 — the runner must never raise
        state.emit(0, "error", None, {"error": f"{type(exc).__name__}: {exc}"})
        return AgentResult(
            STATUS_FAILED, error=f"{type(exc).__name__}: {exc}",
            iterations=iteration, steps=state.steps)

    state.emit(0, "max_iterations", None,
               {"max_iterations": state.max_iterations})
    return AgentResult(
        STATUS_FAILED,
        error=f"max iterations ({state.max_iterations}) reached "
              "without completion",
        iterations=iteration, steps=state.steps,
    )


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
                       steps=state.steps)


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

    for step in range(1, state.max_steps + 1):
        if state.cancelled():
            return {"status": "stopped"}
        state.steps += 1

        message = chat(messages)
        content = (message.get("content") or "").strip()
        calls = normalize_tool_calls(message.get("tool_calls") or [], step)

        state.emit(iteration, "model_message", step, {
            "content": content,
            "tool_calls": calls,
        })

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
            command = tool_metadata(name, arguments).get("label", name)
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
            outcome = execute_tool(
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
                board_path=state.settings.board_path,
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

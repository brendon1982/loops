"""The v2 loop engine: iterations, tool execution, and event emission.

Modelled on ``ralph/main.py`` + ``ralph/iteration.py`` but restructured:

* no filesystem logging — every event goes to an :class:`~ralphman.loop.sinks.EventSink`;
* the model client is injected (a callable ``(messages) -> message``), so
  tests run against a fake client with no network;
* cancellation is a ``threading.Event`` checked between steps and polled
  while a ``run_command`` subprocess is in flight (via the shared
  ``tools/`` ``cancel_check`` hook), so a stop terminates the child
  process tree and the run returns status ``stopped``.

Ownership: the duplicate-detection ladder, normalisation, prompt helpers,
and constants come from the shared canonical modules under ``shared/``;
only the loop-specific pieces (the system-prompt builder, the PROGRESS.md
file fallbacks, the progress store, the sinks) live under ``ralphman/loop/``.
The v1 loop is a frozen disaster-recovery loop and keeps its own copies.
"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from shared.constants import BLOCKED_RE, COMPLETE_RE
from shared.duplicates import (
    ACTION_BLOCK,
    ACTION_STOP,
    ACTION_WARN,
    DuplicateState,
    DuplicateThresholds,
    command_key,
    evaluate_call,
)
from shared.normalization import normalize_tool_calls, normalize_tool_result
from shared.prompts import progress_message, reflection_message
from shared.token_usage import accumulate
from tools.loop_registry_v2 import execute_tool, tool_metadata

from .context import build_system_prompt
from .progress_notes import (
    append_blocked_note,
    append_stuck_note,
    append_progress_section,
)
from .progress_store import ProgressStore

from .settings import Settings
from .sinks import EventSink

#: Loop exit statuses. ``complete`` moves the card to done; ``failed``
#: (error, max iterations, blocked) and ``stopped`` (user stop) move it
#: to failed, per the scheduler lifecycle contract.
STATUS_COMPLETE = "complete"
STATUS_FAILED = "failed"
STATUS_STOPPED = "stopped"


@dataclass
class LoopResult:
    """Outcome of one :func:`run_loop` call."""

    status: str
    error: str = ""
    iterations: int = 0
    final: str = ""


@dataclass
class _RunState:
    """Mutable per-run bookkeeping shared by the engine helpers."""

    sink: EventSink
    workspace: Path
    settings: Settings
    cancel_event: threading.Event
    shell: list[str]
    shell_kind: str
    shell_label: str
    steps: int = 0
    #: Per-iteration token total: the sum of ``completion_tokens``
    #: across every model call in the current iteration whose usage was
    #: known (goal T2 — completion-only; prompt tokens are the running
    #: context and are never summed). ``None`` when no call in the
    #: iteration reported usage. Passed to ``iteration_finish``.
    iteration_tokens: int | None = None
    #: The raw ``{"prompt_max", "completion"}`` accumulator behind
    #: ``iteration_tokens`` (goal T2), kept so the shared helper can
    #: fold in the peak prompt size even though only the completion
    #: sum is reported. ``None`` until the first usable call.
    _token_total: dict | None = None
    started: float = field(default_factory=time.time)
    #: The progress record store (goal C). ``None`` keeps the file-based
    #: PROGRESS.md fallback for standalone CLI use and tests.
    progress_store: ProgressStore | None = None

    def progress_text(self, progress_path: Path) -> str | None:
        """The progress text for the system prompt.

        With a store, the record comes from the goal database; without
        one, the file fallback reads ``progress_path`` (``None`` when
        missing).
        """
        if self.progress_store is not None:
            return self.progress_store.read_for_prompt(
                limit=self.settings.progress_limit)
        from .context import read_text
        return read_text(progress_path)

    def add_progress_note(self, progress_path: Path, section: str) -> None:
        """Append an engine diagnostic note to the progress record."""
        if self.progress_store is not None:
            self.progress_store.append_note(section)
        else:
            append_progress_section(progress_path, section)

    def now(self) -> float:
        return time.time()

    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def emit(self, iteration: int, kind: str, step: int | None,
             payload: dict) -> None:
        self.sink.emit(iteration, kind, step, payload, self.now())


def _make_default_chat(settings: Settings):
    """Build the production model client bound to ``settings``.

    The returned callable takes only the message list (the ``chat``
    contract used by the loop and by injected test fakes) and makes one
    OpenAI-compatible chat call with the settings' base URL, key, model,
    and token cap.
    """
    from .api import chat

    def default_chat(messages: list[dict]) -> dict:
        return chat(settings.base_url, settings.api_key, settings.model,
                    messages, max_tokens=settings.max_tokens)

    return default_chat


def resolve_shell(shell: list[str] | None,
                  shell_kind: str | None,
                  shell_label: str | None) -> tuple[list[str], str, str]:
    """Resolve the shell triple, defaulting to host shell detection.

    Shared by the loop engine and the agent runner (goal 13): when the
    caller passes no shell, :func:`tools.run_command.detect_shell` picks
    the host shell; explicit values are normalised to non-empty strings.
    """
    if shell is None:
        from tools.run_command import detect_shell

        shell, shell_kind, shell_label = detect_shell()
    return list(shell), shell_kind or "posix", shell_label or " ".join(shell)


#: A model turn that opens an XML-style tool call but never closes it is
#: almost always a response truncated by the token cap (the model fell
#: back to text-format tool calls and ran out of tokens mid-tag).
XML_TOOL_CALL_RE = re.compile(r"<tool_call>\s*<function=(\w+)>", re.I)


def _looks_truncated_tool_call(content: str) -> bool:
    """True when content opens an XML tool call that is never closed."""
    if "<tool_call>" not in content:
        return False
    return "</tool_call>" not in content


def _truncated_tool_call_message(content: str) -> str:
    """The nudge sent back when a tool call was truncated mid-tag."""
    return (
        "Your previous response contained a tool call written as XML text "
        "that was cut off before it closed (the response hit the token "
        "limit). Do not write tool calls as XML text: use the structured "
        "tool-call interface instead. If the file you were writing is "
        "large, split it into smaller write_file/append calls."
    )


def run_loop(
    goal_text: str,
    workspace: Path | str,
    sink: EventSink,
    settings: Settings | None = None,
    cancel_event: threading.Event | None = None,
    *,
    chat=None,
    shell: list[str] | None = None,
    shell_kind: str | None = None,
    shell_label: str | None = None,
    instructions: str | None = None,
    progress_store: ProgressStore | None = None,
) -> LoopResult:
    """Run the loop until completion, failure, or cancellation.

    ``goal_text`` overrides the workspace's GOAL.md for this run.
    ``sink`` receives every event; ``settings`` carries the knobs
    (defaults in :class:`~ralphman.loop.settings.Settings`). ``cancel_event`` is
    checked between steps and polled during tool subprocesses; when set,
    the run stops and returns status ``stopped``.

    ``chat`` is the model client: a callable taking the message list and
    returning one assistant message dict (``content``, ``tool_calls``).
    Defaults to the real OpenAI-compatible client from ``ralphman.loop.api``.
    ``shell``/``shell_kind``/``shell_label`` default to the host shell
    detection from ``tools.run_command``.

    ``instructions`` is the loop's instruction text (the system-prompt
    base): the scheduler resolves it from the workspace DB / global
    settings / default. When empty or None, the v2 default prompt text
    (:data:`shared.prompts.DEFAULT_PROMPT`) is used. The v2 path never
    reads ``PROMPT.md``.

    ``progress_store`` (optional, goal C) is the :class:`ProgressStore`
    the loop's progress record lives in: the system prompt's progress
    section comes from ``progress_store.read_for_prompt()``, stuck/blocked
    diagnostics go through ``progress_store.append_note()``, and the
    ``progress_update`` tool executes against the store. When ``None``
    (standalone CLI use, tests), the file-based ``PROGRESS.md`` fallback
    is kept.
    """
    workspace = Path(workspace)
    if not workspace.is_dir():
        raise ValueError(f"workspace is not a directory: {workspace}")
    settings = settings or Settings()
    if cancel_event is None:
        cancel_event = threading.Event()
    if chat is None:
        chat = _make_default_chat(settings)
    shell, shell_kind, shell_label = resolve_shell(shell, shell_kind,
                                                   shell_label)

    state = _RunState(
        sink=sink,
        workspace=workspace,
        settings=settings,
        cancel_event=cancel_event,
        shell=shell,
        shell_kind=shell_kind,
        shell_label=shell_label,
        progress_store=progress_store,
    )

    goal_path = workspace / "GOAL.md"
    progress_path = workspace / "PROGRESS.md"

    previous_stuck_key: str | None = None
    iteration = 0
    try:
        while iteration < settings.max_iterations:
            iteration += 1
            state.iteration_tokens = None
            state._token_total = None
            state.sink.iteration_start(iteration, state.now())
            state.emit(iteration, "iteration_start", None, {
                "model": settings.model,
                "shell": state.shell_label,
            })

            system_prompt = build_system_prompt(
                workspace, goal_path, progress_path,
                goal_text, state.shell_label, instructions,
                progress_text=state.progress_text(progress_path),
                prompt_files=settings.prompt_files,
                prompt_file_limit=settings.prompt_file_limit,
                project_guidance_hint=settings.project_guidance_hint,
            )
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
                    tokens=state.iteration_tokens,
                )
                return _stopped(state, iteration)

            state.sink.iteration_finish(
                iteration, status, state.now(), steps=state.steps,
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
            if status == "stuck":
                _write_stuck_note(state, progress_path, iteration, outcome)
                state.emit(iteration, "stuck", None, {
                    "command": outcome.get("stuck_command", ""),
                    "count": outcome.get("stuck_count", 0),
                })
                stuck_key = outcome.get("stuck_key")
                if stuck_key is not None and previous_stuck_key == stuck_key:
                    _write_blocked_note(state, progress_path, iteration,
                                        outcome.get("stuck_command", ""))
                    state.emit(iteration, "blocked", None,
                               {"reason": "repeated stuck pattern"})
                    return LoopResult(
                        STATUS_FAILED,
                        error="blocked: repeated stuck pattern",
                        iterations=iteration,
                    )
                previous_stuck_key = stuck_key
            else:
                previous_stuck_key = None
                state.emit(iteration, "iteration_end", None,
                           {"status": status})

            if iteration < settings.max_iterations and settings.interval > 0:
                if cancel_event.wait(settings.interval):
                    return _stopped(state, iteration)
    except Exception as exc:  # noqa: BLE001 — the engine must never raise
        state.emit(0, "error", None, {"error": f"{type(exc).__name__}: {exc}"})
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


def _write_stuck_note(state: _RunState, progress_path: Path, iteration: int,
                      outcome: dict) -> None:
    """Record the stuck diagnostic in the progress record.

    With a store, the note text is built here and appended through
    ``progress_store.append_note``; without one, the file-based helper
    keeps its own formatting.
    """
    if state.progress_store is not None:
        state.progress_store.append_note(
            _stuck_note_text(iteration, outcome))
    else:
        append_stuck_note(
            progress_path, iteration,
            outcome.get("stuck_command", ""),
            outcome.get("stuck_count", 0),
            outcome.get("stuck_result", ""),
        )


def _write_blocked_note(state: _RunState, progress_path: Path,
                        iteration: int, command: str) -> None:
    """Record the repeated-stuck-pattern note in the progress record."""
    if state.progress_store is not None:
        state.progress_store.append_note(
            _blocked_note_text(iteration, command))
    else:
        append_blocked_note(progress_path, iteration, command)


def _stuck_note_text(iteration: int, outcome: dict) -> str:
    """The stuck-note section text (store path; mirrors the file helper)."""
    from .progress_notes import fenced
    from shared.normalization import normalize_tool_result

    excerpt = normalize_tool_result(outcome.get("stuck_result", ""))
    if len(excerpt) > 1000:
        excerpt = excerpt[:1000] + "\n... [truncated]"
    return f"""## Stuck

- Iteration: {iteration}
- Identical results: {outcome.get('stuck_count', 0)}
- Do not retry unchanged. Change approach or declare the blocker.

Command:

{fenced(outcome.get('stuck_command', ''))}

Last result:

{fenced(excerpt)}
"""


def _blocked_note_text(iteration: int, command: str) -> str:
    """The blocked-note section text (store path; mirrors the file helper)."""
    from .progress_notes import fenced

    return f"""## Blocked

- Iteration: {iteration}
- The same stuck command repeated across consecutive iterations.
- Stopped with `BLOCKED: repeated stuck pattern`.

Command:

{fenced(command)}
"""


def _run_iteration(state: _RunState, iteration: int, system_prompt: str,
                   chat) -> dict:
    """Run one iteration; returns a dict with ``status`` and details.

    Statuses mirror ``ralph.iteration.IterationResult``: ``complete``,
    ``blocked``, ``stuck``, ``no_action``, ``empty``, ``step_limit``.
    """
    settings = state.settings
    duplicate_states: dict[str, DuplicateState] = {}
    thresholds = DuplicateThresholds(
        warn_at=settings.duplicate_warn_at,
        block_at=settings.duplicate_block_at,
        stop_at=settings.duplicate_stop_at,
    )
    messages: list[dict] = [
        {"role": "system", "content": system_prompt},
        {
            "role": "user",
            "content": (
                "Begin this iteration. Inspect the current workspace, then take "
                "the next step toward GOAL.md. Use the tools for every action."
            ),
        },
    ]

    # The last `progress_steps` turns form the dedicated end-of-iteration
    # phase: the model updates PROGRESS.md there instead of doing work.
    work_steps = max(1, settings.max_steps - settings.progress_steps)
    progress_phase = False
    truncated_retries = 0

    for step in range(1, settings.max_steps + 1):
        if state.cancelled():
            return {"status": "stopped"}
        state.steps += 1

        if step > work_steps and not progress_phase:
            progress_phase = True
            messages.append({
                "role": "user",
                "content": progress_message(settings.progress_steps),
            })
            state.emit(iteration, "progress_phase", step, {
                "progress_steps": settings.progress_steps,
            })

        message = chat(messages)
        content = (message.get("content") or "").strip()
        calls = normalize_tool_calls(message.get("tool_calls") or [], step)

        usage = message.get("usage")
        state.emit(iteration, "model_message", step, {
            "content": content,
            "tool_calls": calls,
            "usage": usage,
        })

        # Accumulate the per-iteration token total (goal T2):
        # completion tokens only — prompt tokens are the running
        # context, re-sent on every call, and are never summed.
        # Calls whose usage is missing or malformed are skipped
        # (goal 64).
        total = accumulate(state._token_total, usage)
        if total is not None:
            state._token_total = total
            state.iteration_tokens = total["completion"]

        # A truncated XML tool call is not a real turn: nudge the model
        # to retry with a structured call instead of ending the iteration
        # with ``no_action``. Bounded so a persistently broken model
        # cannot burn the whole step budget on retries.
        if not calls and _looks_truncated_tool_call(content):
            truncated_retries += 1
            if truncated_retries > settings.max_truncated_tool_call_retries:
                state.emit(iteration, "truncated_tool_call_gave_up", step, {
                    "content": content,
                    "retries": truncated_retries,
                })
                state.emit(iteration, "no_action", step,
                           {"content": content})
                return {"status": "no_action", "final": content}
            state.emit(iteration, "truncated_tool_call", step, {
                "content": content,
                "retry": truncated_retries,
            })
            messages.append({"role": "assistant", "content": content})
            messages.append({"role": "user",
                             "content": _truncated_tool_call_message(content)})
            continue

        if calls:
            messages.append({
                "role": "assistant",
                "content": content or None,
                "tool_calls": calls,
            })
            outcome = _execute_calls(state, iteration, step, messages, calls,
                                     duplicate_states, thresholds)
            if outcome is not None:
                return outcome
            continue

        if content:
            if COMPLETE_RE.search(content):
                if progress_phase:
                    state.emit(iteration, "complete_ignored", step,
                               {"content": content})
                    continue
                return {"status": "complete", "final": content}
            if BLOCKED_RE.search(content):
                if progress_phase:
                    state.emit(iteration, "blocked_ignored", step,
                               {"content": content})
                    continue
                return {"status": "blocked", "final": content}
            state.emit(iteration, "no_action", step, {"content": content})
            return {"status": "no_action", "final": content}

        state.emit(iteration, "empty_response", step, {})
        return {"status": "empty", "final": ""}

    state.emit(iteration, "step_limit", None,
               {"max_steps": settings.max_steps})
    return {"status": "step_limit", "final": ""}


def _execute_calls(state: _RunState, iteration: int, step: int,
                   messages: list[dict], calls: list[dict],
                   duplicate_states: dict[str, DuplicateState],
                   thresholds: DuplicateThresholds) -> dict | None:
    """Execute one assistant turn's tool calls.

    Returns an iteration-ending result dict (stuck) or None to continue
    the step loop.
    """
    blocked_commands: list[str] = []
    stuck: dict | None = None

    for call in calls:
        if state.cancelled():
            return {"status": "stopped"}
        call_id = call["id"]
        name = call["function"]["name"]
        raw_arguments = call["function"]["arguments"]
        skipped = False

        if stuck is not None:
            skipped = True
            result = ("error: iteration stopped after a duplicate loop; "
                      "this command was not run")
            exit_code = None
            elapsed = 0.0
            timed_out = False
            command = ""
        else:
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
                key = None
            else:
                key = command_key(name, arguments)
                decision_state = (duplicate_states.get(key)
                                  if key is not None else None)
                decision = evaluate_call(decision_state,
                                         thresholds=thresholds)
                if decision.action in (ACTION_BLOCK, ACTION_STOP):
                    attempts = decision.count
                    result = decision.block_text + (
                        f"intent: {key}\n"
                        f"command: {command}"
                    )
                    exit_code = None
                    elapsed = 0.0
                    timed_out = False
                    state.emit(iteration, "duplicate_blocked", step, {
                        "command": command,
                        "intent": key,
                        "count": attempts,
                    })
                    if decision.action == ACTION_STOP:
                        result += "\niteration stopped: duplicate loop"
                        stuck = {
                            "status": "stuck",
                            "final": f"stuck: {command}",
                            "stuck_key": key,
                            "stuck_command": command,
                            "stuck_count": attempts,
                            "stuck_result": decision_state.last_result,
                        }
                        state.emit(iteration, "stuck", step, {
                            "command": command,
                            "intent": key,
                            "count": attempts,
                        })
                    else:
                        decision_state.blocked_count += 1
                        blocked_commands.append(command)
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
                        search_skip_dirs=state.settings.search_skip_dirs,
                        search_context_lines=state.settings.search_context_lines,
                        search_max_matches=state.settings.search_max_matches,
                        search_line_max_chars=state.settings.search_line_max_chars,
                        board_path=state.settings.board_path,
                        progress_read=(
                            state.progress_store.read
                            if state.progress_store is not None else None
                        ),
                        progress_write=(
                            state.progress_store.replace
                            if state.progress_store is not None else None
                        ),
                        progress_max_read=state.settings.max_output,
                    )
                    result = outcome.result
                    exit_code = outcome.exit_code
                    elapsed = outcome.duration_s
                    timed_out = outcome.timed_out
                    normalized = normalize_tool_result(result)
                    if decision_state is None or normalized != decision_state.last_result:
                        decision_state = DuplicateState(last_result=normalized)
                    else:
                        decision_state.same_count += 1
                        decision_state.blocked_count = 0
                    if key is not None:
                        duplicate_states[key] = decision_state
                    if decision.action == ACTION_WARN:
                        result += decision.warning
                        state.emit(iteration, "duplicate_warning", step, {
                            "command": command,
                            "intent": key,
                            "count": decision_state.same_count,
                        })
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

    if stuck is not None:
        return stuck
    if blocked_commands:
        messages.append({
            "role": "user",
            "content": reflection_message(blocked_commands[0]),
        })
        state.emit(iteration, "reflection", step,
                   {"command": blocked_commands[0]})
    return None
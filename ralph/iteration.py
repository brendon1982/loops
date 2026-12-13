"""The per-iteration loop: model turns, tool execution, duplicate ladder,
promise handling, and the end-of-iteration progress phase."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from tools.loop_registry import TOOLS, execute_tool, tool_metadata

import ralph as _ralph
from .constants import (
    BLOCKED_RE,
    COMPLETE_RE,
    DEFAULT_PROGRESS_STEPS,
)
from .context import append_jsonl
from .duplicates import (
    ACTION_BLOCK,
    ACTION_STOP,
    ACTION_WARN,
    DuplicateState,
    DuplicateThresholds,
    command_key,
    evaluate_call,
)
from .normalization import normalize_tool_calls, normalize_tool_result
from .prompts import progress_message, reflection_message


def tool_precedence_nudge() -> str:
    """Return the tool-precedence block for the loop registry's tools.

    The tool names are read from the loop registry's specs at runtime
    (never hardcoded), and the language list from the language plugin
    registry. This lives in the iteration module because the v1 island
    guard only grandfathered ``tools`` imports in this file; the
    registry import is lazy so a registry that cannot be imported
    yields no nudge instead of breaking the prompt.
    """
    try:
        from tools.nudge import tool_precedence_nudge as _generate
        from tools.code.descriptions import supported_languages_text
    except Exception:  # noqa: BLE001 - no nudge beats a broken prompt
        return ""
    names = [spec["function"]["name"] for spec in TOOLS]
    return _generate(names, supported_languages_text())


@dataclass
class IterationResult:
    status: str
    final: str = ""
    stuck_key: str | None = None
    stuck_command: str = ""
    stuck_count: int = 0
    stuck_result: str = ""


def _execute_tool(name: str, arguments: dict, **kwargs):
    """Dispatch through the package namespace so ``ralph.execute_tool``
    patches are honoured."""
    return _ralph.execute_tool(name, arguments, **kwargs)


def run_iteration(
    *,
    iteration: int,
    max_steps: int,
    progress_steps: int = DEFAULT_PROGRESS_STEPS,
    system_prompt: str,
    workspace: Path,
    base_url: str,
    api_key: str,
    model: str,
    shell: list[str],
    shell_kind: str,
    shell_label: str,
    command_timeout: float,
    max_output: int,
    log_path: Path,
    verbose: bool,
    max_tokens: int = None,
    poll_interval: float = None,
    kill_grace_timeout: float = None,
    taskkill_timeout: float = None,
    max_write_size: int = None,
    max_edit_hunks: int = None,
    search_skip_dirs: str = None,
    search_context_lines: int = None,
    search_max_matches: int = None,
    search_line_max_chars: int = None,
    code_tools_enabled: bool = None,
    code_tools_max_file_size: int = None,
    code_outline_max_entries: int = None,
    code_search_def_max_results: int = None,
    code_search_def_max_bytes: int = None,
    code_search_node_max_results: int = None,
    code_tools_dry_run_default: bool = None,
    code_edit_node_max_replacements: int = None,
) -> IterationResult:
    duplicate_states: dict[str, DuplicateState] = {}
    thresholds = DuplicateThresholds()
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
    append_jsonl(
        log_path,
        {
            "event": "iteration_start",
            "iteration": iteration,
            "model": model,
            "shell": shell_label,
        },
    )

    # The last `progress_steps` turns of the iteration form the dedicated
    # end-of-iteration phase: the model is explicitly instructed to update
    # PROGRESS.md there instead of doing more work.
    work_steps = max(1, max_steps - progress_steps)
    progress_phase = False

    for step in range(1, max_steps + 1):
        if step > work_steps and not progress_phase:
            progress_phase = True
            messages.append({"role": "user", "content": progress_message(progress_steps)})
            append_jsonl(
                log_path,
                {
                    "event": "progress_phase",
                    "iteration": iteration,
                    "step": step,
                    "progress_steps": progress_steps,
                },
            )
            if verbose:
                print(
                    f"[ralph]   step {step}: end-of-iteration progress phase "
                    f"({progress_steps} step(s))"
                )
        # Resolved through the package namespace so tests can patch
        # ``ralph.chat`` and have the change take effect here.
        chat_kwargs = {}
        if max_tokens is not None:
            chat_kwargs["max_tokens"] = max_tokens
        message = _ralph.chat(base_url, api_key, model, messages,
                              **chat_kwargs)
        content = (message.get("content") or "").strip()
        raw_calls = message.get("tool_calls") or []
        calls = normalize_tool_calls(raw_calls, step)

        append_jsonl(
            log_path,
            {
                "event": "assistant",
                "iteration": iteration,
                "step": step,
                "content": content,
                "tool_calls": calls,
                "usage": message.get("usage"),
            },
        )

        if verbose and content:
            print(f"[ralph]   assistant: {content}")

        if calls:
            messages.append(
                {
                    "role": "assistant",
                    "content": content or None,
                    "tool_calls": calls,
                }
            )
            blocked_commands: list[str] = []
            blocked_targets: list[str | None] = []
            stuck_info: IterationResult | None = None

            for call in calls:
                call_id = call["id"]
                name = call["function"]["name"]
                raw_arguments = call["function"]["arguments"]
                skipped = False

                if stuck_info is not None:
                    skipped = True
                    result = (
                        "error: iteration stopped after a duplicate loop; "
                        "this command was not run"
                    )
                    exit_code = None
                    elapsed = 0.0
                    timed_out = False
                    command = ""
                else:
                    try:
                        arguments = json.loads(raw_arguments or "{}")
                        if not isinstance(arguments, dict):
                            raise ValueError("arguments must be a JSON object")
                        metadata = tool_metadata(name, arguments)
                        command = metadata.get("label", name)
                    except (json.JSONDecodeError, ValueError) as exc:
                        result = f"error: tool arguments are not valid JSON: {exc}"
                        exit_code = None
                        elapsed = 0.0
                        timed_out = False
                        command = ""
                        key = None
                    else:
                        key = command_key(name, arguments,
                                          shell_kind=shell_kind)
                        state = duplicate_states.get(key) if key is not None else None
                        decision = evaluate_call(state, thresholds=thresholds)
                        if decision.action in (ACTION_BLOCK, ACTION_STOP):
                            attempts = decision.count
                            result = decision.block_text + (
                                f"intent: {key}\n"
                                f"command: {command}"
                            )
                            exit_code = None
                            elapsed = 0.0
                            timed_out = False
                            append_jsonl(
                                log_path,
                                {
                                    "event": "duplicate_blocked",
                                    "iteration": iteration,
                                    "step": step,
                                    "command": command,
                                    "intent": key,
                                    "count": attempts,
                                },
                            )
                            if decision.action == ACTION_STOP:
                                result += "\niteration stopped: duplicate loop"
                                stuck_info = IterationResult(
                                    status="stuck",
                                    final=f"stuck: {command}",
                                    stuck_key=key,
                                    stuck_command=command,
                                    stuck_count=attempts,
                                    stuck_result=state.last_result,
                                )
                                append_jsonl(
                                    log_path,
                                    {
                                        "event": "stuck",
                                        "iteration": iteration,
                                        "step": step,
                                        "command": command,
                                        "intent": key,
                                        "count": attempts,
                                    },
                                )
                                print(
                                    f"[ralph]   step {step}: duplicate loop stopped: "
                                    f"{command}"
                                )
                            else:
                                state.blocked_count += 1
                                blocked_commands.append(command)
                                # Carry the target file (when the call
                                # has one) into the reflection so it can
                                # name the concrete better action.
                                blocked_targets.append(
                                    str(metadata.get("path") or "") or None
                                )
                                print(
                                    f"[ralph]   step {step}: duplicate blocked: {command}"
                                )
                        else:
                            if verbose:
                                print(f"[ralph]   step {step}: {command}")
                            tool_kwargs = {}
                            if poll_interval is not None:
                                tool_kwargs["poll_interval"] = poll_interval
                            if kill_grace_timeout is not None:
                                tool_kwargs["kill_grace_timeout"] = kill_grace_timeout
                            if taskkill_timeout is not None:
                                tool_kwargs["taskkill_timeout"] = taskkill_timeout
                            if max_write_size is not None:
                                tool_kwargs["max_write_size"] = max_write_size
                            if search_skip_dirs is not None:
                                tool_kwargs["search_skip_dirs"] = [
                                    d.strip() for d in search_skip_dirs.split(",")
                                    if d.strip()
                                ]
                            if search_context_lines is not None:
                                tool_kwargs["search_context_lines"] = (
                                    search_context_lines)
                            if search_max_matches is not None:
                                tool_kwargs["search_max_matches"] = (
                                    search_max_matches)
                            if search_line_max_chars is not None:
                                tool_kwargs["search_line_max_chars"] = (
                                    search_line_max_chars)
                            if code_tools_enabled is not None:
                                tool_kwargs["code_tools_enabled"] = (
                                    code_tools_enabled)
                            if code_tools_max_file_size is not None:
                                tool_kwargs["code_outline_max_file_size"] = (
                                    code_tools_max_file_size)
                            if code_outline_max_entries is not None:
                                tool_kwargs["code_outline_max_entries"] = (
                                    code_outline_max_entries)
                            if code_search_def_max_results is not None:
                                tool_kwargs["code_search_def_max_results"] = (
                                    code_search_def_max_results)
                            if code_search_def_max_bytes is not None:
                                tool_kwargs["code_search_def_max_bytes"] = (
                                    code_search_def_max_bytes)
                            if code_search_node_max_results is not None:
                                tool_kwargs["code_search_node_max_results"] = (
                                    code_search_node_max_results)
                            if code_tools_dry_run_default is not None:
                                tool_kwargs["code_dry_run_default"] = (
                                    code_tools_dry_run_default)
                            if code_edit_node_max_replacements is not None:
                                tool_kwargs["code_edit_node_max_replacement_lines"] = (
                                    code_edit_node_max_replacements)
                            outcome = _execute_tool(
                                name,
                                arguments,
                                workspace=workspace,
                                shell=shell,
                                shell_kind=shell_kind,
                                timeout=command_timeout,
                                max_output=max_output,
                                **tool_kwargs,
                            )
                            result = outcome.result
                            exit_code = outcome.exit_code
                            elapsed = outcome.duration_s
                            timed_out = outcome.timed_out
                            normalized = normalize_tool_result(result)
                            if state is None or normalized != state.last_result:
                                state = DuplicateState(last_result=normalized)
                            else:
                                state.same_count += 1
                                state.blocked_count = 0
                            if key is not None:
                                duplicate_states[key] = state
                            if decision.action == ACTION_WARN:
                                result += decision.warning
                                append_jsonl(
                                    log_path,
                                    {
                                        "event": "duplicate_warning",
                                        "iteration": iteration,
                                        "step": step,
                                        "command": command,
                                        "intent": key,
                                        "count": state.same_count,
                                    },
                                )
                            print(
                                f"[ralph]   step {step}: {name} -> "
                                f"exit={exit_code} {elapsed:.2f}s"
                                + (" TIMEOUT" if timed_out else "")
                            )
                            if verbose:
                                print(result)

                append_jsonl(
                    log_path,
                    {
                        "event": "tool_result",
                        "iteration": iteration,
                        "step": step,
                        "call_id": call_id,
                        "name": name,
                        "command": command,
                        "exit_code": exit_code,
                        "duration_s": round(elapsed, 3),
                        "timed_out": timed_out,
                        "result": result,
                        "skipped": skipped,
                    },
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": result,
                    }
                )

            if stuck_info is not None:
                return stuck_info
            if blocked_commands:
                messages.append(
                    {
                        "role": "user",
                        "content": reflection_message(
                            blocked_commands[0],
                            target=next(
                                (t for t in blocked_targets if t), None
                            ),
                        ),
                    }
                )
                append_jsonl(
                    log_path,
                    {
                        "event": "reflection",
                        "iteration": iteration,
                        "step": step,
                        "command": blocked_commands[0],
                    },
                )
            continue

        if content:
            if COMPLETE_RE.search(content):
                if progress_phase:
                    # The end-of-iteration phase only updates PROGRESS.md;
                    # a COMPLETE promise here must not end the loop. Record
                    # it and let the iteration finish normally.
                    append_jsonl(
                        log_path,
                        {
                            "event": "complete_ignored",
                            "iteration": iteration,
                            "step": step,
                            "content": content,
                        },
                    )
                    if verbose:
                        print(
                            "[ralph]   ignoring COMPLETE promise during the "
                            "end-of-iteration progress phase"
                        )
                    continue
                append_jsonl(
                    log_path,
                    {"event": "complete", "iteration": iteration, "content": content},
                )
                return IterationResult("complete", content)
            if BLOCKED_RE.search(content):
                if progress_phase:
                    # Same reasoning as COMPLETE: a BLOCKED promise during
                    # the progress phase is ignored so the loop continues.
                    append_jsonl(
                        log_path,
                        {
                            "event": "blocked_ignored",
                            "iteration": iteration,
                            "step": step,
                            "content": content,
                        },
                    )
                    if verbose:
                        print(
                            "[ralph]   ignoring BLOCKED promise during the "
                            "end-of-iteration progress phase"
                        )
                    continue
                append_jsonl(
                    log_path,
                    {"event": "blocked", "iteration": iteration, "content": content},
                )
                return IterationResult("blocked", content)

            print("[ralph]   assistant stopped without a tool call")
            append_jsonl(
                log_path,
                {"event": "no_action", "iteration": iteration, "content": content},
            )
            return IterationResult("no_action", content)

        print("[ralph]   empty assistant response")
        append_jsonl(
            log_path,
            {"event": "empty_response", "iteration": iteration},
        )
        return IterationResult("empty", "")

    append_jsonl(
        log_path,
        {"event": "step_limit", "iteration": iteration, "max_steps": max_steps},
    )
    return IterationResult("step_limit", "")

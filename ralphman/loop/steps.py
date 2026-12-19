"""Iteration execution and tool-call handling for the loop engine.

Split out of the former ``ralphman/loop/engine.py``: the per-iteration
step loop (:func:`run_iteration`), the assistant-turn tool-call
executor (:func:`execute_calls`), and the truncated-XML-tool-call
detection helpers.
"""

from __future__ import annotations

import json
import logging
import re

from shared.constants import BLOCKED_RE, COMPLETE_RE
from shared.context_pressure import (
    DEFAULT_KEEP_RECENT,
    NudgeDecision,
    collapse_tool_results,
    nudge_text,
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
from shared.normalization import normalize_tool_calls, normalize_tool_result
from shared.provider_capabilities import capabilities_for
from shared.prompts import progress_message, reflection_message
from shared.token_usage import accumulate
from tools.loop_registry_v2 import execute_tool, tool_metadata
from tools.compact import LOOP_TOOL_NAME

from .state import _RunState

logger = logging.getLogger("ralphman.loop.steps")

#: A model turn that opens an XML-style tool call but never closes it is
#: almost always a response truncated by the token cap (the model fell
#: back to text-format tool calls and ran out of tokens mid-tag).
#: The clients now surface ``finish_reason`` on the returned message,
#: which enables a ground-truth replacement for this content regex
#: (``finish_reason == "length"``) — a deliberate behavior change kept
#: out of the observability goal that introduced it.
XML_TOOL_CALL_RE = re.compile(r"<tool_call>\s*<function=(\w+)>", re.I)


def looks_truncated_tool_call(content: str) -> bool:
    """True when content opens an XML tool call that is never closed."""
    if "<tool_call>" not in content:
        return False
    return "</tool_call>" not in content


def truncated_tool_call_message(content: str) -> str:
    """The nudge sent back when a tool call was truncated mid-tag."""
    return (
        "Your previous response contained a tool call written as XML text "
        "that was cut off before it closed (the response hit the token "
        "limit). Do not write tool calls as XML text: use the structured "
        "tool-call interface instead. If the file you were writing is "
        "large, split it into smaller write_file/append calls."
    )


def run_iteration(state: _RunState, iteration: int, system_prompt: str,
                  chat) -> dict:
    """Run one iteration; returns a dict with ``status`` and details.

    Statuses mirror ``ralph.iteration.IterationResult``: ``complete``,
    ``blocked``, ``stuck``, ``no_action``, ``empty``, ``step_limit``.
    """
    settings = state.settings
    duplicate_states: dict[str, DuplicateState] = {}
    thresholds = DuplicateThresholds(
        enabled=settings.duplicate_detection_enabled,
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
                "the next step toward the goal. Use the tools for every action."
            ),
        },
    ]

    # The last `progress_steps` turns form the dedicated end-of-iteration
    # phase: the model updates the progress record there instead of doing work.
    work_steps = max(1, settings.max_steps - settings.progress_steps)
    progress_phase = False
    truncated_retries = 0

    # Context-pressure nudge state for this iteration (mirrors the
    # chat's turn loop): one NudgeDecision per iteration — "at most
    # once" is per iteration — fed each model call's usage and asked
    # before the next call whether the threshold was crossed.
    nudge = NudgeDecision()

    for step in range(1, settings.max_steps + 1):
        if state.cancelled():
            return {"status": "stopped"}
        state.iteration_steps += 1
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

        # Context-pressure nudge (advisory only, at most once per
        # iteration, mirrored from the chat's turn loop): when the last
        # known context pressure crossed the ``compactAtPercent``
        # threshold and the message list has collapsible tool results,
        # inject one user-style nudge message before the next call.
        # The event keeps the message log diagnosable; the model
        # decides what (if anything) to do about it.
        if nudge.should_nudge(messages, {"compactAtPercent":
                                         settings.compact_at_percent}):
            text = nudge_text(nudge.last_percent)
            messages.append({"role": "user", "content": text})
            state.emit(iteration, "context_nudge", step, {
                "percent": nudge.last_percent,
                "content": text,
            })

        message = chat(messages)
        content = (message.get("content") or "").strip()
        calls = normalize_tool_calls(message.get("tool_calls") or [], step)

        usage = message.get("usage")
        # Track the percent for the nudge state machine (skip-don't-zero:
        # unusable usage leaves the last known percent unchanged).
        nudge.observe(usage, settings.context_window)
        state.emit(iteration, "model_message", step, {
            "content": content,
            "tool_calls": calls,
            "usage": usage,
        })

        # Accumulate the per-iteration token total:
        # completion tokens only — prompt tokens are the running
        # context, re-sent on every call, and are never summed.
        # Calls whose usage is missing or malformed are skipped
        #.
        total = accumulate(state._token_total, usage)
        if total is not None:
            state._token_total = total
            state.iteration_tokens = total["completion"]

        # A truncated XML tool call is not a real turn: nudge the model
        # to retry with a structured call instead of ending the iteration
        # with ``no_action``. Bounded so a persistently broken model
        # cannot burn the whole step budget on retries.
        if not calls and looks_truncated_tool_call(content):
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
                             "content": truncated_tool_call_message(content)})
            continue

        if calls:
            messages.append({
                "role": "assistant",
                "content": content or None,
                "tool_calls": calls,
            })
            outcome = execute_calls(state, iteration, step, messages, calls,
                                    duplicate_states, thresholds, nudge)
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


def _make_loop_compact_fn(state: _RunState, iteration: int, step: int,
                          messages: list[dict], nudge: NudgeDecision):
    """Build the compact callable for one assistant turn.

    The callable ``compact(summary) -> dict`` the ``compact`` tool runs
    against this iteration's in-memory message list: it collapses older
    tool results (keep-recent) via
    :func:`shared.context_pressure.collapse_tool_results` and records
    the compaction as an iteration event (the message log is the
    diagnosability surface). ``nudge`` is reset afterwards: the
    compaction is the pressure relief, so a later crossing may nudge
    again. The input list is never mutated in place — the new list is
    swapped into the caller's list so every later reference (including
    the live ``messages`` in ``execute_calls``) sees the collapse.
    """
    def loop_compact_fn(summary: str) -> dict:
        before = list(messages)
        total = sum(1 for m in before
                    if isinstance(m, dict) and m.get("role") == "tool")
        if total <= DEFAULT_KEEP_RECENT:
            return {"collapsed": 0, "stripped_chars": 0}
        collapsed = collapse_tool_results(
            before, summary, keep_recent=DEFAULT_KEEP_RECENT)
        stripped_chars = sum(
            len(m.get("content") or "") for m in before
            if isinstance(m, dict) and m.get("role") == "tool"
        ) - sum(
            len(m.get("content") or "") for m in collapsed
            if isinstance(m, dict) and m.get("role") == "tool"
        )
        count = total - DEFAULT_KEEP_RECENT
        messages[:] = collapsed
        nudge.nudged = False
        nudge.last_percent = None
        state.emit(iteration, "compact", step, {
            "collapsed": count,
            "stripped_chars": stripped_chars,
            "summary_chars": len(summary or ""),
            "keep_recent": DEFAULT_KEEP_RECENT,
        })
        return {"collapsed": count, "stripped_chars": stripped_chars}

    return loop_compact_fn


def execute_calls(state: _RunState, iteration: int, step: int,
                  messages: list[dict], calls: list[dict],
                  duplicate_states: dict[str, DuplicateState],
                  thresholds: DuplicateThresholds,
                  nudge: NudgeDecision | None = None) -> dict | None:
    """Execute one assistant turn's tool calls.

    Returns an iteration-ending result dict (stuck) or None to continue
    the step loop. ``nudge`` (optional) is the iteration's context-
    pressure nudge state machine: it is reset when the ``compact`` tool
    runs (the compaction relieves the pressure), so a later threshold
    crossing may nudge again.
    """
    blocked_commands: list[str] = []
    stuck: dict | None = None
    loop_compact_fn = (
        _make_loop_compact_fn(state, iteration, step, messages, nudge)
        if nudge is not None else None)
    # Whether this provider's dialect accepts images in tool results
    # (the same capability that gates the ``read_image`` slot). When
    # off, any image payload a tool produced is dropped from the
    # in-memory tool message — the drop is deliberate, never silent.
    tool_result_images = (
        capabilities_for(state.settings.provider).tool_result_images)

    for call in calls:
        if state.cancelled():
            return {"status": "stopped"}
        call_id = call["id"]
        name = call["function"]["name"]
        raw_arguments = call["function"]["arguments"]

        if stuck is not None:
            result = ("error: iteration stopped after a duplicate loop; "
                      "this command was not run")
            exit_code = None
            elapsed = 0.0
            timed_out = False
            command = ""
            images = None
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
                images = None
            else:
                key = command_key(name, arguments,
                                  shell_kind=state.shell_kind)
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
                    images = None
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
                        read_image_max_size=state.settings.read_image_max_size,
                        search_skip_dirs=state.settings.search_skip_dirs,
                        search_context_lines=state.settings.search_context_lines,
                        search_max_matches=state.settings.search_max_matches,
                        search_line_max_chars=state.settings.search_line_max_chars,
                        code_tools_enabled=state.settings.code_tools_enabled,
                        code_outline_max_file_size=(
                            state.settings.code_tools_max_file_size),
                        code_outline_max_entries=(
                            state.settings.code_outline_max_entries),
                        code_search_def_max_results=(
                            state.settings.code_search_def_max_results),
                        code_search_def_max_bytes=(
                            state.settings.code_search_def_max_bytes),
                        code_search_node_max_results=(
                            state.settings.code_search_node_max_results),
                        code_edit_node_max_replacement_lines=(
                            state.settings.code_edit_node_max_replacements),
                        code_dry_run_default=(
                            state.settings.code_tools_dry_run_default),
                        code_workspace_languages=(
                            state.settings.code_workspace_languages),
                        board_path=state.settings.board_path,
                        session_id=state.session_id,
                        progress_read=(
                            state.progress_store.read
                            if state.progress_store is not None else None
                        ),
                        progress_write=(
                            state.progress_store.replace
                            if state.progress_store is not None else None
                        ),
                        progress_max_read=state.settings.max_output,
                        loop_compact_fn=(
                            loop_compact_fn
                            if name == LOOP_TOOL_NAME else None
                        ),
                    )
                    result = outcome.result
                    exit_code = outcome.exit_code
                    elapsed = outcome.duration_s
                    timed_out = outcome.timed_out
                    # The tool's image payloads (currently only
                    # ``read_image`` produces them) ride on the
                    # in-memory tool message for this turn only — the
                    # loop never persists them. When the provider does
                    # not accept tool-result images the payloads are
                    # dropped from the message (debug-logged: the drop
                    # is deliberate, never silent). Duplicate detection
                    # and event emission keep working on the text
                    # ``result`` alone.
                    images = outcome.images
                    if images and not tool_result_images:
                        logger.debug(
                            "provider %r does not accept tool-result "
                            "images; dropping %d image(s) from the "
                            "result of %s",
                            state.settings.provider, len(images), name)
                        images = None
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

        tool_message = {
            "role": "tool",
            "tool_call_id": call_id,
            "content": result,
        }
        if images:
            tool_message["attachments"] = images
        messages.append(tool_message)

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

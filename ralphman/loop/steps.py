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
from shared.context_pressure import NudgeDecision, nudge_text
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
from tools.read_skill import TOOL_NAME as READ_SKILL_TOOL_NAME

from .state import _RunState
from .tool_seams import make_loop_compact_fn, make_read_skill_fn

logger = logging.getLogger("ralphman.loop.steps")

#: A model turn that opens an XML-style tool call but never closes it
#: is a response that ran out of tokens mid-tag. The authoritative
#: ``finish_reason == "length"`` path (see ``run_iteration``) covers
#: truncation detected from the response metadata; this content regex
#: stays for a different failure mode — a ``stop`` turn whose text
#: looks like a tool call that never emitted a structured call, which
#: the stop reason cannot detect.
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


def length_truncated_message() -> str:
    """The nudge sent back when a turn was truncated at the token cap."""
    return (
        "Your previous response was cut off because it hit the maximum "
        "response length. Break the remaining work into smaller steps: "
        "emit the part you can finish now, then make tool calls to "
        "continue (e.g. append the rest of a large file in a separate "
        "call)."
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
    length_truncated_retries = 0

    # Context-pressure nudge state for this iteration (mirrors the
    # chat's turn loop): one NudgeDecision per iteration — "at most
    # once" is per iteration — fed each model call's usage and asked
    # before the next call whether the token budget was crossed.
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
        # known prompt exceeded the token budget (window minus the
        # response cap minus the reserve) and the message list has
        # collapsible tool results, inject one user-style nudge message
        # before the next call; the model decides what to do about it.
        if nudge.should_nudge(messages, context_window=settings.context_window,
                              max_tokens=settings.max_tokens):
            room = nudge.room_left(settings.context_window,
                                   settings.max_tokens)
            text = nudge_text(room)
            messages.append({"role": "user", "content": text})
            state.emit(iteration, "context_nudge", step, {
                "prompt_tokens": nudge.last_prompt_tokens,
                "room_tokens": room,
                "content": text,
            })

        message = chat(messages)
        content = (message.get("content") or "").strip()
        calls = normalize_tool_calls(message.get("tool_calls") or [], step)
        finish_reason = message.get("finish_reason")

        usage = message.get("usage")
        # Track the prompt tokens for the nudge state machine (skip-
        # don't-zero: unusable usage leaves the last known count unchanged).
        nudge.observe(usage)
        state.emit(iteration, "model_message", step, {
            "content": content,
            "tool_calls": calls,
            "usage": usage,
            "finish_reason": finish_reason,
        })

        # A turn truncated at the token cap (``finish_reason ==
        # "length"``) is surfaced: the warning names the configured cap
        # and the completion usage, which makes a max-tokens
        # misconfiguration visible instead of silent. When the turn
        # produced tool calls they are valid and the turn proceeds —
        # only a text-only truncated turn gets nudged to retry, bounded
        # like the truncated-tool-call retry above.
        if finish_reason == "length":
            completion_tokens = None
            if isinstance(usage, dict):
                completion_tokens = usage.get("completion_tokens")
            logger.warning(
                "response truncated at the token cap (max_tokens=%d, "
                "completion_tokens=%s, iteration=%d step=%d)",
                settings.max_tokens, completion_tokens,
                iteration, step)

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
        if finish_reason == "length" and not calls:
            length_truncated_retries += 1
            if length_truncated_retries > settings.max_length_truncated_retries:
                state.emit(iteration, "length_truncated_gave_up", step, {
                    "content": content,
                    "retries": length_truncated_retries,
                })
                state.emit(iteration, "no_action", step,
                           {"content": content})
                return {"status": "no_action", "final": content}
            state.emit(iteration, "length_truncated", step, {
                "content": content,
                "retry": length_truncated_retries,
            })
            messages.append({"role": "assistant", "content": content})
            messages.append({"role": "user",
                             "content": length_truncated_message()})
            continue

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
        make_loop_compact_fn(state, iteration, step, messages, nudge)
        if nudge is not None else None)
    # The loop's ``read_skill`` resolution seam (built once per turn;
    # only the ``read_skill`` call receives it, like ``loop_compact_fn``).
    read_skill_fn = make_read_skill_fn(state)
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
                        compact_summary_max_chars=(
                            state.settings.compact_summary_max_chars
                        ),
                        loop_compact_fn=(
                            loop_compact_fn
                            if name == LOOP_TOOL_NAME else None
                        ),
                        read_skill_fn=(
                            read_skill_fn
                            if name == READ_SKILL_TOOL_NAME else None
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

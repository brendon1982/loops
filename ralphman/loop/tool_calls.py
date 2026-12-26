"""Assistant-turn tool-call execution for the loop engine.

Moved here from ``ralphman/loop/steps.py`` (a cohesive unit: the
duplicate ladder, the tool dispatch, and the tool-result bookkeeping
for one assistant turn); :func:`ralphman.loop.steps.run_iteration`
imports and re-exports :func:`execute_calls` so existing imports keep
working.
"""

from __future__ import annotations

import json
import logging

from shared.context_pressure import NudgeDecision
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
from shared.provider_capabilities import capabilities_for
from shared.prompts import reflection_message
from tools.loop_registry_v2 import execute_tool, tool_metadata
from tools.compact import LOOP_TOOL_NAME
from tools.read_skill import TOOL_NAME as READ_SKILL_TOOL_NAME

from .context_recovery import ContextRecovery
from .state import _RunState
from .tool_seams import make_loop_compact_fn, make_read_skill_fn

logger = logging.getLogger("ralphman.loop.tool_calls")


def _context_stats_result(state: _RunState, iteration: int, step: int,
                          nudge: NudgeDecision | None,
                          recovery: ContextRecovery | None) -> str:
    """The ``context_window_stats`` tool result, JSON-serialized.

    Built from the engine's live state: the settings trio, the run's
    :class:`NudgeDecision` (last report, observed growth, nudged flag),
    and — when the iteration's :class:`ContextRecovery` is available —
    the SAME pre-flight estimate the guard computes (one estimate, not
    two: the builder receives the engine's estimate as its anchor and
    reports no appended delta, because the engine's estimate already
    carries the collapse accumulator the builder would not know about).
    Without ``recovery`` the estimate is unavailable and the builder
    leaves the estimate/room/percentage fields ``None`` — the result
    says which figures are exact lines and which are estimates.
    """
    settings = state.settings
    if recovery is not None and nudge is not None:
        estimate = recovery.estimate()
        stats = build_context_stats(
            context_window=settings.context_window,
            max_tokens=settings.max_tokens,
            last_prompt_tokens=estimate,
            observed_growth=nudge.observed_growth,
            appended_delta_tokens=0,
            reserve=None,
            nudge_fired=nudge.nudged)
        stats["estimate_basis"] = "engine_preflight_estimate"
    else:
        stats = build_context_stats(
            context_window=settings.context_window,
            max_tokens=settings.max_tokens,
            last_prompt_tokens=(nudge.last_prompt_tokens
                                if nudge is not None else None),
            observed_growth=(nudge.observed_growth
                             if nudge is not None else None),
            appended_delta_tokens=0,
            nudge_fired=(nudge.nudged if nudge is not None else False))
        stats["estimate_basis"] = "engine_estimate_unavailable"
    state.emit(iteration, "context_stats_requested", step, stats)
    return json.dumps(stats)


def execute_calls(state: _RunState, iteration: int, step: int,
                  messages: list[dict], calls: list[dict],
                  duplicate_states: dict[str, DuplicateState],
                  thresholds: DuplicateThresholds,
                  nudge: NudgeDecision | None = None,
                  recovery: ContextRecovery | None = None) -> dict | None:
    """Execute one assistant turn's tool calls.

    Returns an iteration-ending result dict (stuck) or None to continue
    the step loop. ``nudge`` (optional) is the iteration's context-
    pressure nudge state machine: it is reset when the ``compact`` tool
    runs (the compaction relieves the pressure), so a later threshold
    crossing may nudge again. ``recovery`` (optional) is the iteration's
    :class:`ContextRecovery`: it feeds the ``context_window_stats``
    branch the engine's own pre-flight estimate — one estimate, never a
    second derivation.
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

        if stuck is not None and name != CONTEXT_WINDOW_STATS_TOOL_NAME:
            result = ("error: iteration stopped after a duplicate loop; "
                      "this command was not run")
            exit_code = None
            elapsed = 0.0
            timed_out = False
            command = ""
            images = None
        elif stuck is None and name == CONTEXT_WINDOW_STATS_TOOL_NAME:
            # Read-only stats: no workspace scope, no side effects, and
            # the duplicate ladder never fires on the tool (a repeated
            # identical stats call is legitimate — a model inspecting
            # its own budget twice in one turn must not be blocked).
            # The estimate comes
            # from the iteration's ContextRecovery — the SAME
            # anchor/estimate the pre-flight guard uses, so the
            # reported figure can never disagree with a refusal
            # decision (without ``recovery`` the engine-anchored
            # figures are unavailable and the tool says so).
            result = _context_stats_result(state, iteration, step, nudge,
                                           recovery)
            exit_code = None
            elapsed = 0.0
            timed_out = False
            command = name
            images = None
            state.emit(iteration, "tool_call", step, {
                "call_id": call_id,
                "name": name,
                "command": command,
                "arguments": {},
            })
            state.emit(iteration, "tool_result", step, {
                "call_id": call_id,
                "name": name,
                "command": command,
                "exit_code": exit_code,
                "duration_s": 0.0,
                "timed_out": False,
                "result": result,
            })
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
                    # The ``goal_phase`` executing event marks the tool
                    # phase boundary for the client's status indicator
                    # (mirrors the tool_call emit below).
                    state.emit(iteration, "goal_phase", step,
                               {"phase": "executing"})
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

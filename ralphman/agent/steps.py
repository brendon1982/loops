"""Iteration execution and tool-call handling for the agent runner.

Split out of ``ralphman/agent/runner.py``, mirroring the loop
package's ``engine.py`` / ``steps.py`` separation: the per-iteration
step loop (:func:`_run_iteration`) and the assistant-turn tool-call
executor (:func:`_execute_calls`), plus the chat-client capability
probe (:func:`_chat_accepts_tool_specs`).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import TYPE_CHECKING

from shared.context_pressure import (
    DEFAULT_KEEP_RECENT,
    NudgeDecision,
    collapse_tool_results,
    nudge_text,
)
from shared.normalization import normalize_tool_calls
from shared.prompts import progress_message
from shared.token_usage import accumulate

if TYPE_CHECKING:  # pragma: no cover — typing only; avoids a circular
    # import (``runner`` re-exports this module's helpers).
    from .runner import _AgentState


def _make_loop_compact_fn(state: _AgentState, iteration: int, step: int,
                          messages: list[dict],
                          nudge: NudgeDecision) -> Callable[[str], dict]:
    """Build the agent's compact callable for one assistant turn.

    Mirrors the v2 loop's ``ralphman/loop/steps.py`` builder: the
    callable ``compact(summary) -> dict`` the ``compact`` tool runs
    against the run's in-memory message list — it collapses older tool
    results (keep-recent) via
    :func:`shared.context_pressure.collapse_tool_results` and records
    the compaction as an event (the message log is the diagnosability
    surface). ``nudge`` is reset afterwards: the compaction is the
    pressure relief, so a later crossing may nudge again. The input
    list is never mutated in place — the new list is swapped into the
    caller's list so every later reference (including the live
    ``messages`` in ``_execute_calls``) sees the collapse.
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


def _run_iteration(state: _AgentState, iteration: int, system_prompt: str,
                   chat, nudge: NudgeDecision | None = None) -> dict:
    """Run one iteration; returns a dict with ``status`` and details.

    Statuses: ``complete`` (text reply, no tool calls), ``stopped``
    (cancelled), ``empty`` (blank reply), ``step_limit`` (the step cap
    was exhausted).

    End-of-iteration progress phase (mirrors the loop engine's
    ``run_iteration``): when the run has a progress store and
    ``progress_steps > 0``, the last ``progress_steps`` steps of the
    iteration form a dedicated phase — the model updates the progress
    record there instead of doing work. A plain-text reply during the
    phase does NOT complete the run (the loop ignores complete/blocked
    promises there too); the run completes on a text reply outside the
    phase. Like the loop, the phase simply runs its steps: nothing ends
    it early. The record is model-written only — the engine writes no
    diagnostic notes for pipeline runs (there is no stuck ladder here).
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

    # The last ``progress_steps`` turns form the dedicated
    # end-of-iteration phase: the model updates the progress record
    # there instead of doing work. Disabled (``None``/0, or no store)
    # keeps the pre-phase behaviour: every step is a working step.
    progress_steps = (
        state.progress_steps
        if state.progress_store is not None else None
    )
    if progress_steps is None or progress_steps <= 0:
        work_steps = state.max_steps
        progress_phase = False
    else:
        work_steps = max(1, state.max_steps - progress_steps)
        progress_phase = False

    # Context-pressure nudge state: the runner owns one NudgeDecision
    # per run (the "at most once" guard is once-per-run, not
    # once-per-iteration) and passes it in. A caller that omits it gets
    # a per-iteration decision instead — the loop engine's contract.
    if nudge is None:
        nudge = NudgeDecision()

    for step in range(1, state.max_steps + 1):
        if state.cancelled():
            return {"status": "stopped"}
        state.iteration_steps += 1
        state.steps += 1

        if step > work_steps and not progress_phase:
            progress_phase = True
            messages.append({
                "role": "user",
                "content": progress_message(progress_steps),
            })
            state.emit(iteration, "progress_phase", step, {
                "progress_steps": progress_steps,
            })

        # Context-pressure nudge (advisory only, at most once per run,
        # skipped when nothing is compactable): inject the nudge
        # message and emit the event before the next call once the last
        # known percent crosses the threshold.
        if nudge.should_nudge(messages, {"compactAtPercent":
                                         state.settings.compact_at_percent}):
            text = nudge_text(nudge.last_percent)
            messages.append({"role": "user", "content": text})
            state.emit(iteration, "context_nudge", step, {
                "percent": nudge.last_percent,
                "content": text,
            })

        message = chat(messages, **chat_kwargs)
        content = (message.get("content") or "").strip()
        calls = normalize_tool_calls(message.get("tool_calls") or [], step)

        usage = message.get("usage")
        # Track the percent for the nudge state machine (skip-don't-zero:
        # unusable usage leaves the last known percent unchanged).
        nudge.observe(usage, state.settings.context_window)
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
            _execute_calls(state, iteration, step, messages, calls,
                           nudge=nudge)
            continue

        if content:
            if progress_phase:
                # Mirror the loop's guard: a promise-style reply during
                # the progress phase does not complete the run — the
                # phase keeps going until its steps run out.
                state.emit(iteration, "complete_ignored", step,
                           {"content": content})
                continue
            return {"status": "complete", "final": content}

        state.emit(iteration, "empty_response", step, {})
        return {"status": "empty", "final": ""}

    state.emit(iteration, "step_limit", None,
               {"max_steps": state.max_steps})
    return {"status": "step_limit", "final": ""}


def _execute_calls(state: _AgentState, iteration: int, step: int,
                   messages: list[dict], calls: list[dict],
                   nudge: NudgeDecision | None = None) -> None:
    """Execute one assistant turn's tool calls, appending tool results.

    ``nudge`` (optional) is the run's context-pressure nudge state
    machine: it is reset when the ``compact`` tool runs (the compaction
    relieves the pressure), so a later threshold crossing may nudge
    again.
    """
    loop_compact_fn = (
        _make_loop_compact_fn(state, iteration, step, messages, nudge)
        if nudge is not None else None)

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
                proposal_context=state.proposal_context,
                session_id=state.session_id,
                # The per-feature progress record (pipeline runs):
                # ``progress_update`` executes against the store the
                # same way the v2 loop engine wires it. ``None`` keeps
                # the tool's "not wired" error path. The callables are
                # round-scoped when the run carries a ``progress_round``:
                # the step reads and writes only its round's row;
                # ``None`` keeps the no-round (concatenated-view)
                # behaviour. The tool itself stays store-agnostic — the
                # round dimension lives entirely in this wiring.
                progress_read=(
                    (lambda: state.progress_store.read(
                        round=state.progress_round))
                    if state.progress_store is not None else None
                ),
                progress_write=(
                    (lambda text: state.progress_store.replace(
                        text, round=state.progress_round))
                    if state.progress_store is not None else None
                ),
                progress_max_read=state.settings.max_output,
                # The agent's compact branch runs against this run's
                # in-memory message list (same wiring as the v2 loop's
                # ``execute_calls``): the callable is only routed to the
                # compact call; every other tool sees ``None``.
                loop_compact_fn=(
                    loop_compact_fn
                    if name == "compact" else None
                ),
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

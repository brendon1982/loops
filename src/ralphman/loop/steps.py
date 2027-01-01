"""Iteration execution and tool-call handling for the loop engine.

Split out of the former ``ralphman/loop/engine.py``: the per-iteration
step loop (:func:`run_iteration`) and the assistant-turn tool-call
executor (:func:`execute_calls`). The truncated-response detection
helpers live in :mod:`ralphman.loop.truncation`; the context-recovery
ladder in :mod:`ralphman.loop.context_recovery`.
"""

from __future__ import annotations

import json
import logging
from contextlib import ExitStack

from ralphman.shared.constants import BLOCKED_RE, COMPLETE_RE
from ralphman.shared.context_pressure import NudgeDecision, nudge_text
from ralphman.shared.normalization import normalize_tool_calls
from ralphman.shared.prompts import progress_message
from ralphman.shared.token_usage import accumulate

from .context_recovery import (
    CONTEXT_EXHAUSTED_ERROR,
    ContextRecovery,
    is_context_exceeded,
)
from .state import _RunState
from .tool_calls import execute_calls as _execute_calls
from .truncation import (
    length_truncated_message,
    looks_truncated_tool_call,
    truncated_tool_call_message,
)

logger = logging.getLogger("ralphman.loop.steps")


def _emit_recovery_event(state: _RunState, iteration: int, step: int,
                         kind: str, payload: dict) -> None:
    """Emit one recovery-ladder event at the current step."""
    state.emit(iteration, kind, step, payload)


def run_iteration(state: _RunState, iteration: int, system_prompt: str,
                  chat) -> dict:
    """Run one iteration; returns a dict with ``status`` and details.

    Statuses: ``complete``, ``blocked``, ``no_action``, ``empty``,
    ``step_limit``. ``context_exhausted`` is the loop's own addition:
    the context recovery ladder ran out of checkpoints and no request
    could be sent without crossing the window.

    The forced-progress latch is one-shot for this iteration: it is
    consumed when the work phase ends early because of it (the forced
    phase runs in THIS iteration and the latch is cleared). The latch
    is only live between a work-phase step boundary and the iteration's
    exit: a request that has not been consumed by the entry clear
    arrived mistimed by definition (already in the progress phase, or
    during the inter-iteration wait) and is discarded — entry and every
    exit path clear it, so a request never inherits into a later
    iteration.

    Every model call is preceded by a ``goal_phase`` event carrying
    ``{"mode": "thinking"}`` — the client's in-flight status indicator
    keys on it (the tool-execution half of the indicator is emitted per
    tool call in :mod:`ralphman.loop.tool_calls`).
    """
    settings = state.settings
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
    forced_progress = False
    truncated_retries = 0
    length_truncated_retries = 0

    # Context recovery for this iteration: one ContextRecovery per
    # iteration wraps the nudge state machine ("at most once" is per
    # iteration) and the message-list bookkeeping — turn-boundary
    # checkpoints, the pre-flight estimate, and the collapse/rewind
    # ladder. The seed is checkpointed: it is the last safe rewind
    # target.
    recovery = ContextRecovery(
        messages, context_window=settings.context_window,
        max_tokens=settings.max_tokens)
    nudge = recovery.nudge
    recovery.record_checkpoint()

    # The latch is only live between a work-phase step boundary and
    # this iteration's exit. At entry, a latch that is still set was
    # not consumed by this iteration's work phase ending early — it
    # arrived mistimed (e.g. during the inter-iteration wait, after
    # the previous iteration's exit clear ran) and is discarded here.
    state.clear_force_progress()

    # Every exit path clears the latch before the iteration ends: a
    # request that has not been consumed by the work phase ending
    # early (e.g. one that arrived during the progress phase) must not
    # leak into the next iteration. The inter-iteration window after
    # this return is covered by the NEXT iteration's entry clear.
    with ExitStack() as exit_stack:
        exit_stack.callback(state.clear_force_progress)

        for step in range(1, settings.max_steps + 1):
            if state.cancelled():
                return {"status": "stopped"}
            state.iteration_steps += 1
            state.steps += 1

            # The forced signal (set out of band, e.g. by the scheduler's
            # ``force_progress_current``) ends the work phase at this step
            # boundary: the progress phase starts immediately instead of
            # waiting for the step count. It never kills in-flight tool
            # subprocesses — step boundaries are all it is observed at. The
            # latch is cleared at the boundary: consumed when the phase is
            # forced (this iteration's request is spent), discarded when
            # the step count triggered the phase anyway.
            forced_request = state.force_progressed() and not progress_phase
            if (step > work_steps or forced_request) and not progress_phase:
                progress_phase = True
                forced_progress = state.force_progressed()
                state.clear_force_progress()
                messages.append({
                    "role": "user",
                    "content": progress_message(settings.progress_steps,
                                                forced=forced_progress),
                })
                state.emit(iteration, "progress_phase", step, {
                    "progress_steps": settings.progress_steps,
                    "forced": forced_progress,
                })

            # Pre-flight: never send a request that provably cannot fit the
            # window. The estimate is last-known prompt tokens plus the
            # content added since; over budget, run the deterministic
            # recovery ladder (collapse older tool results, then rewind to
            # earlier turn boundaries) before the nudge check. When the
            # ladder cannot clear the budget the iteration fails legibly
            # instead of sending a doomed request.
            if recovery.over_budget():
                if not recovery.recover(
                        lambda kind, payload, step=step: _emit_recovery_event(
                            state, iteration, step, kind, payload)):
                    logger.error(
                        "context recovery exhausted: iteration=%d step=%d "
                        "estimate=%s window=%d max_tokens=%d",
                        iteration, step, recovery.estimate(),
                        settings.context_window, settings.max_tokens)
                    state.emit(iteration, "context_exhausted", step, {
                        "estimate": recovery.estimate(),
                        "context_window": settings.context_window,
                        "max_tokens": settings.max_tokens,
                    })
                    return {"status": "context_exhausted",
                            "error": CONTEXT_EXHAUSTED_ERROR}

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

            # The model call with its reactive backstop: when the estimate
            # was wrong and the provider still rejects the request as
            # context-exceeded, run the FORCED recovery path once (collapse
            # unconditionally — the rejection disproves the estimate — then
            # the usual rewind loop) and retry. When the ladder runs out of
            # checkpoints the request provably cannot fit: the iteration
            # reports ``context_exhausted`` instead of sending the doomed
            # retry. Any other failure of the retry propagates untouched.
            #
            # The ``goal_phase`` thinking event fires just before the call
            # (and once per attempt: a forced-recovery retry is still a
            # model call in flight).
            state.emit(iteration, "goal_phase", step, {"mode": "thinking"})
            try:
                message = chat(messages)
            except Exception as exc:
                if not is_context_exceeded(exc):
                    raise
                logger.warning(
                    "model call rejected as context-exceeded; running the "
                    "forced recovery path once (iteration=%d step=%d)",
                    iteration, step, exc_info=True)
                if not recovery.recover_after_rejection(
                        lambda kind, payload, step=step: _emit_recovery_event(
                            state, iteration, step, kind, payload)):
                    logger.error(
                        "forced context recovery exhausted: iteration=%d "
                        "step=%d window=%d max_tokens=%d",
                        iteration, step, settings.context_window,
                        settings.max_tokens)
                    state.emit(iteration, "context_exhausted", step, {
                        "estimate": recovery.estimate(),
                        "context_window": settings.context_window,
                        "max_tokens": settings.max_tokens,
                    })
                    return {"status": "context_exhausted",
                            "error": CONTEXT_EXHAUSTED_ERROR}
                state.emit(iteration, "goal_phase", step, {"mode": "thinking"})
                message = chat(messages)

            content = (message.get("content") or "").strip()
            calls = normalize_tool_calls(message.get("tool_calls") or [], step)
            finish_reason = message.get("finish_reason")

            usage = message.get("usage")
            # Track the prompt tokens for the nudge state machine and the
            # recovery estimate (skip-don't-zero: unusable usage leaves the
            # last known count unchanged).
            recovery.observe_usage(usage)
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
                # Checkpoint before the assistant turn is appended: the
                # length before it is the last safe rewind target for this
                # turn (a checkpoint mid-turn could orphan a tool_calls
                # entry).
                recovery.record_checkpoint()
                messages.append({
                    "role": "assistant",
                    "content": content or None,
                    "tool_calls": calls,
                })
                outcome = execute_calls(state, iteration, step, messages, calls,
                                        nudge, recovery=recovery)
                if outcome is not None:
                    return outcome
                continue

            if content:
                if COMPLETE_RE.search(content):
                    # In a FORCED progress phase the markers are honored:
                    # the forced report is the iteration's natural end, so
                    # the model must be able to declare done. The
                    # unforced (step-count-triggered) phase keeps ignoring
                    # them.
                    if progress_phase and not forced_progress:
                        state.emit(iteration, "complete_ignored", step,
                                   {"content": content})
                        continue
                    return {"status": "complete", "final": content}
                if BLOCKED_RE.search(content):
                    if progress_phase and not forced_progress:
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
                  nudge: NudgeDecision | None = None,
                  recovery=None) -> dict | None:
    """Re-export of :func:`ralphman.loop.tool_calls.execute_calls`.

    The implementation moved to :mod:`ralphman.loop.tool_calls`; the
    name stays importable from here so existing call sites keep working.
    """
    return _execute_calls(state, iteration, step, messages, calls,
                          nudge, recovery=recovery)


#!/usr/bin/env python3
"""Chat engine: runs a chat turn against the OpenAI-compatible API.

The chat uses the chat tool registry (``tools.chat_registry``) and the
same API settings (base URL, model) as the loop, read from the loop
settings file. The API key comes from the environment, exactly like the
loop (``RALPH_API_KEY`` / ``OPENAI_API_KEY``).

Prompt constants and message building live in
:mod:`ralphman.chat_engine.context`; the tool-callable factories and
compaction helpers live in :mod:`ralphman.chat_engine.tools_fn`.
"""

from __future__ import annotations

import json
import logging
import os
import sys

# The Ralph loop package and the tools registries live in the workspace
# root (the parent of ralphman/) — three levels up — for the server runs.
_WORKSPACE_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _WORKSPACE_ROOT not in sys.path:
    sys.path.insert(0, _WORKSPACE_ROOT)

from .cancel import TurnCancelled
from .context import (
    CHAT_DUPLICATE_BLOCK_AT,
    CHAT_DUPLICATE_STOP_AT_DEFAULT,
    CHAT_DUPLICATE_WARN_AT,
    api_key_from_env,
    build_chat_messages,
    resolve_chat_context,
    resolve_compact_mode,
)
from .park import dangling_parkable_calls
from .repair import (
    INTERRUPTED_CALL_RESULT,
    repair_orphan_tool_calls,
)
from .tool_batch import make_batch_executor
from .tools_fn import (  # noqa: F401 - re-exported via this module

    _compact_nudge_text,
    _compactable_tool_call_ids,
    _emit_context_usage,
    _load_compactions,
    _make_tool_kwargs,
    _maybe_nudge_compact,
    make_nudge_rearm_cell,
)

from shared.context_pressure import NudgeDecision

from tools.chat_registry import TOOLS as _CHAT_TOOL_SPECS
from tools.compact import compact_spec_for as _compact_spec_for

# _resolve_turn_workspace (the per-turn scope resolution) lives in
# :mod:`ralphman.chat_engine.scope`; re-exported here so the existing
# ``from chat_engine.turn import _resolve_turn_workspace`` call sites
# keep working.
from .scope import _resolve_turn_workspace  # noqa: F401
from .watch import _parked_events

logger = logging.getLogger("ralphman.chat_engine.turn")


def run_chat_turn(*, store, chat_id: str, user_text: str, settings: dict,
                  workspace, shell, shell_kind: str,
                  shell_label: str = None, command_timeout: float,
                  max_output: int, api_key: str = None,
                  chat_fn=None, emit=None, should_cancel=None,
                  duplicate_stop_at: int = CHAT_DUPLICATE_STOP_AT_DEFAULT,
                  duplicate_detection_enabled: bool = True,
                  max_tokens: int = None,
                  poll_interval: float = None,
                  kill_grace_timeout: float = None,
                  taskkill_timeout: float = None,
                  max_write_size: int = None,
                  max_edit_hunks: int = None,
                  read_image_max_size: int = None,
                  query_limit: int = None,
                  search_limit: int = None,
                  search_skip_dirs: list = None,
                  search_context_lines: int = None,
                  search_max_matches: int = None,
                  search_line_max_chars: int = None,
                  compact_summary_max_chars: int = None,
                  user_attachments: list = None,
                  user_messages: list = None,
                  drain_queued=None,
                  clear_stop_flag=None) -> dict:
    """Run one chat turn: user message, model turns, tool execution.

    ``chat_fn`` defaults to ``shared.api_router.chat`` with the
    provider-gated tool list (``tools.chat_registry.tools_for``) and can
    be replaced in tests. Returns the assistant reply text. Every
    lifecycle event (``turn_started``, ``message``, ``turn_completed``,
    ``turn_cancelled``, ``turn_error``, plus the duplicate-ladder
    events) goes out through ``emit``; ``should_cancel()`` is checked
    at the loop top and between tool calls — a True there stops the
    turn and raises :class:`TurnCancelled` (a ``cancel_check`` callable
    is passed to tool execution too, killing in-flight subprocesses).
    A cancel that lands mid tool batch persists an interruption
    placeholder result for every announced call the batch never
    answered, so the stored transcript stays well-formed the moment
    the turn ends (the turn-start orphan guard remains the repair net
    for other leak paths).

    Before the first model call the turn-start orphan guard runs
    (:func:`chat_engine.repair.repair_orphan_tool_calls`): dangling
    non-watch tool calls left by a cancelled or crashed batch are
    answered with placeholder results so the API view stays
    well-formed. Watch calls are the parking signal and are never
    repaired here.

    Repeated identical tool calls within one turn are detected by the
    duplicate ladder (warn at 2, block at 3, stop at
    ``duplicate_stop_at``, default 8); the state is per-turn only.
    ``duplicate_detection_enabled`` is the kill switch: when False the
    ladder never trips.

    ``user_messages`` is the batch-delivery seam: a list of
    ``{"text": str, "attachments": list|None}`` dicts persisted as
    distinct user messages in order before the model loop runs (the
    queue dispatcher drains the whole queue into one turn through it).
    It replaces ``user_text``/``user_attachments`` when given; neither
    of those may also be set (a ``ValueError`` guards the misuse).

    ``drain_queued()`` is the mid-turn injection seam: called at the
    loop top and after every complete tool-batch loop (the only
    well-formed points — a user message must never land between an
    assistant message with pending tool calls and its results). Each
    returned record is persisted as its own user message through the
    same ``_add`` path. Default None — nothing is ever injected
    mid-turn. ``clear_stop_flag()`` runs once before any injected
    message is persisted (the injection counts as "the user has
    spoken"); default None — the stop flag is left alone.

    Every injected record also publishes a ``queue_removed`` event
    (per row id) through ``emit``, on the chat's own channel: the
    strip row the earlier ``queued`` event appended is dropped in
    place, so a message injected mid-turn never leaves a stale row
    after the turn ends (the end-of-turn dispatch only publishes
    ``queue_drained`` when IT drains a batch).
    """
    from functools import partial

    from shared import api_router
    # The turn's effective workspace: the chat's ``scoped_root`` when
    # set and still existing, else the caller-passed server default.
    # Re-read every turn (see ``_resolve_turn_workspace``); everything
    # downstream (workspace note, batch executor, dispatch) flows from
    # this single parameter — no second workspace channel exists.
    workspace = _resolve_turn_workspace(store, chat_id, workspace)
    from tools.chat_registry import tools_for
    from tools.shell_aware_tools import shell_aware_specs
    from shared.duplicates import DuplicateThresholds
    from shared.provider_capabilities import capabilities_for
    from shared.prompts import chat_reflection_message

    # The per-call tool-kwargs builder lives in :mod:`tools_fn` next to
    # the callable factories it wires; bind this turn's store, chat,
    # settings, and execution limits so the batch executor only passes
    # the call id.
    _tool_kwargs = partial(
        _make_tool_kwargs,
        store=store, chat_id=chat_id, settings=settings,
        workspace=workspace,
        compact_summary_max_chars=compact_summary_max_chars,
        poll_interval=poll_interval,
        kill_grace_timeout=kill_grace_timeout,
        taskkill_timeout=taskkill_timeout,
        max_write_size=max_write_size,
        max_hunks=max_edit_hunks,
        read_image_max_size=read_image_max_size,
        query_limit=query_limit,
        search_limit=search_limit,
        search_skip_dirs=search_skip_dirs,
        search_context_lines=search_context_lines,
        search_max_matches=search_max_matches,
        search_line_max_chars=search_line_max_chars, nudge_cell=None)
    # The re-arm cell the compact callable reaches the turn's nudge
    # guard through; the decision is filled in below at construction.
    nudge_cell = make_nudge_rearm_cell()
    _tool_kwargs = partial(_tool_kwargs, nudge_cell=nudge_cell)

    if chat_fn is None:
        # Provider-aware dispatch: the ``provider`` setting selects the
        # client (openai-compatible or anthropic); missing/unknown values
        # fall back to the openai-compatible client.
        chat_fn = partial(api_router.chat,
                          provider=settings.get("provider"))

    thresholds = DuplicateThresholds(
        enabled=duplicate_detection_enabled,
        warn_at=CHAT_DUPLICATE_WARN_AT,
        block_at=CHAT_DUPLICATE_BLOCK_AT,
        stop_at=int(duplicate_stop_at),
    )
    # Whether this provider's dialect accepts images in tool results.
    # When off, any image payload a tool produced is dropped from both
    # the API view and the persisted message (debug-logged: deliberate,
    # never silent). Duplicate state is per-turn only: never persisted.
    provider_caps = capabilities_for(settings.get("provider"))
    tool_result_images = provider_caps.tool_result_images
    # The chat tool list is provider-gated: ``read_image`` is offered
    # only when the provider accepts images in tool results. The
    # ``run_command`` description names the shell this turn actually
    # executes with (the resolved triple from ``chat_api``'s detection);
    # without a label the list stays static.
    chat_tools = tools_for(provider_caps)
    if shell_label:
        chat_tools = shell_aware_specs(chat_tools, shell, shell_kind,
                                       shell_label)
    # The compact tool's description must describe EXACTLY the
    # compaction view mode this turn applies: swap the registry's
    # strip-mode spec for the mode-selected copy (the tool name is
    # shared; the registry list is never mutated).
    compact_mode = resolve_compact_mode(settings)
    chat_tools = [_compact_spec_for(compact_mode)
                  if spec.get("function", {}).get("name") == "compact"
                  else spec
                  for spec in chat_tools]

    duplicate_states: dict = {}
    if api_key is None:
        api_key = api_key_from_env()
    if emit is None:
        emit = lambda event_type, payload: None  # noqa: E731
    if should_cancel is None:
        should_cancel = lambda: False  # noqa: E731

    def _add(role, content, **kwargs):
        """Persist one message and emit it as a ``message`` event.

        The event payload wraps the stored message with its ``chatId`` so
        subscribers of the shared stream can tell which chat it belongs to.
        """
        message = store.add_message(chat_id, role, content, **kwargs)
        emit("message", dict(message, chatId=chat_id))
        return message

    def _persist_cancellations(exc) -> None:
        """Persist interrupted tool results when a turn is stopped.

        The cancel context on :class:`TurnCancelled` names the calls
        that never got a result (announced but not executed before the
        cancel landed): each is persisted with the interruption
        placeholder via ``store.add_message`` — NOT through ``_add`` —
        so the stored transcript is well-formed the moment the turn
        ends without emitting extra ``message`` events: the cancel
        event already told subscribers the turn ended, and the
        placeholders are bookkeeping for the next turn, not user-
        visible chat messages (the turn-start repair in
        :mod:`chat_engine.repair` persists its placeholders the same
        quiet way). The cancel path itself is the deterministic producer
        (a user Stop between the announce and the batch); the
        turn-start orphan guard stays as the repair net for any other
        leak path. Watch calls are the parking signal and are never
        touched (``interrupted_ids`` excludes them by design: watch
        calls in a batch park the turn, which never cancels).
        """
        interrupted = getattr(exc, "interrupted_ids", None) or []
        for call_id in interrupted:
            store.add_message(chat_id, "tool", INTERRUPTED_CALL_RESULT,
                              tool_call_id=call_id)
            logger.info(
                "chat %s: persisted interruption placeholder for tool "
                "call %s (turn cancelled mid-batch)", chat_id, call_id)

    def _inject_queued() -> int:
        """Deliver one batch of mid-turn queued messages. True if any.

        Runs ONLY at the well-formed points (loop top after the
        cancel check, after a complete tool batch): the queue is
        drained, the stop flag cleared once for the whole batch, and
        every record persisted as its own user message in insertion
        order — reaching the bus and the live transcript through the
        engine's ``_add`` path. Each drained row also publishes
        ``queue_removed`` (its id) so the strip row the earlier
        ``queued`` event appended is dropped in place — the injection
        pops the row, so the strip must not keep it.
        """
        items = drain_queued() or []
        if not items:
            return False
        if clear_stop_flag is not None:
            clear_stop_flag()
        for item in items:
            _add("user", item.get("text"),
                 attachments=item.get("attachments"))
            emit("queue_removed", {"chatId": chat_id,
                                   "id": item.get("id")})
        return True

    base_url = str(settings.get("baseUrl", "")).rstrip("/")
    # An empty model is fine: ``shared.api_client.chat`` resolves the
    # endpoint's first model (cached per base_url) and raises
    # ``ModelResolutionError`` when none is available.
    model = str(settings.get("model") or "")

    emit("turn_started", {"chatId": chat_id})
    history = store.list_messages(chat_id)
    # Turn-start orphan guard (dangling non-watch tool call ->
    # placeholder results): see :mod:`chat_engine.repair`.
    if repair_orphan_tool_calls(store, chat_id, history):
        history = store.list_messages(chat_id)
    if user_messages is not None:
        # A batch turn is not a resume turn: ``user_text`` /
        # ``user_attachments`` must be None; anything else is a
        # caller bug.
        if user_text is not None or user_attachments is not None:
            raise ValueError(
                "run_chat_turn: user_messages replaces user_text / "
                "user_attachments; pass one form only.")
        # Batch delivery: each queued item lands as its own user
        # message, in order, before the model loop runs.
        for item in user_messages:
            _add("user", item.get("text"),
                 attachments=item.get("attachments"))
        history = store.list_messages(chat_id)
    elif user_text is not None:
        # Watch parking: a chat with a dangling watch call is parked —
        # upstream, the only paths that could wedge a user message
        # between the call and its result are blocked while parked
        # (mid-turn injection defers at the boundaries, and queued
        # sends wait in the queue), so no placeholder is ever needed
        # here. A resume turn runs from the persisted history
        # only: the dispatcher-appended result is already stored, no
        # user text is appended.
        _add("user", user_text, attachments=user_attachments)
        history = store.list_messages(chat_id)
    # Inject the current chat's title and id into the system
    # message so the agent knows its own name without any tool call.
    chat_context = resolve_chat_context(store, chat_id)
    # The API view is built from the stored history minus the
    # compacted tool results. The compaction list is loaded at turn
    # start and refreshed after every successful compact tool call so a
    # mid-turn compaction takes effect on the next model call.
    compactions = _load_compactions(store, chat_id)
    # ``compact_mode`` was resolved once near the tool list (the
    # spec-description swap above); every view rebuild below reuses it
    # so the system-prompt note and the view rules never disagree.
    messages = build_chat_messages(
        history, settings, chat_context=chat_context,
        compactions=compactions, strip_compacted=True,
        workspace=workspace, tool_specs=_CHAT_TOOL_SPECS,
        compact_mode=compact_mode)

    # The shared nudge-decision helper tracks the last known percent
    # (from the most recent model call carrying usable usage) and the
    # ``compactAtPercent`` threshold: at most one nudge per
    # threshold-crossing segment, and a successful mid-turn compaction
    # re-arms the guard through ``nudge_cell`` (the loop engine's
    # re-arm).
    nudge_decision = NudgeDecision()
    nudge_cell["nudge"] = nudge_decision

    # The compaction cell is SHARED with the batch executor: a compact
    # call mid-batch refreshes it in place, and every API-view rebuild
    # (executor or loop) reads it — one dict, not two.
    state_box = {"compactions": compactions}

    def _rebuild_messages(history):
        """A fresh API view over ``history`` (the compaction list is
        whatever the batch executor last recorded)."""
        return build_chat_messages(
            history, settings, chat_context=chat_context,
            compactions=state_box["compactions"], strip_compacted=True,
            workspace=workspace, tool_specs=_CHAT_TOOL_SPECS,
            compact_mode=compact_mode)

    def _rebind_api_view():
        """Re-read history and rebuild the API view IN PLACE (the
        batch executor holds ``messages``, so rebinding would orphan
        its appends). Compactions come from ``state_box``: the
        executor may have refreshed them mid-turn."""
        nonlocal history
        history = store.list_messages(chat_id)
        messages[:] = _rebuild_messages(history)

    def _refresh_history():
        nonlocal history
        history = store.list_messages(chat_id)

    run_batch = make_batch_executor(
        store=store, chat_id=chat_id, settings=settings,
        messages=messages, workspace=workspace, shell=shell,
        shell_kind=shell_kind, command_timeout=command_timeout,
        max_output=max_output, add_message=_add, emit=emit,
        tool_kwargs_fn=_tool_kwargs, thresholds=thresholds,
        duplicate_states=duplicate_states,
        tool_result_images=tool_result_images,
        should_cancel=should_cancel,
        refresh_history=_refresh_history,
        rebuild_messages=_rebuild_messages, state_box=state_box)

    reply = ""
    # No round limit: the loop runs until the model replies without tool
    # calls. Repeated identical calls are handled by the duplicate ladder
    # (warn -> block -> reflect -> stop at the configured threshold).
    while True:
        if should_cancel():
            # Loop-top cancel: no batch was announced for THIS round;
            # any danglers belong to an earlier turn and stay with the
            # turn-start orphan guard.
            emit("turn_cancelled", {"chatId": chat_id})
            raise TurnCancelled("Turn cancelled.")
        # Mid-turn injection boundary: queued messages picked up at the
        # loop top (next to the cancel check) land BEFORE the model
        # call; a history with dangling parkable calls is parked —
        # a parked turn defers like end-of-turn dispatch does, and the
        # messages stay queued for the resume turn.
        if drain_queued is not None and not dangling_parkable_calls(history):
            if _inject_queued():
                _rebind_api_view()
        # The advisory compact nudge (see
        # :func:`tools_fn._maybe_nudge_compact`): the model decides
        # whether to compact — the engine never force-compacts.
        _maybe_nudge_compact(messages, history, compactions,
                             nudge_decision, settings, _add)
        chat_kwargs = {}
        if max_tokens is not None:
            chat_kwargs["max_tokens"] = max_tokens
        message = chat_fn(base_url, api_key, model, messages,
                          tools=chat_tools, **chat_kwargs)
        content = (message.get("content") or "").strip()
        tool_calls = message.get("tool_calls") or []
        # Token usage, when carried: persisted on the assistant
        # message (None stores nothing — no empty dict), published over
        # the bus channel for the UI meter (never zeros when unknown),
        # and remembered for the next nudge check — computed from fresh
        # usage, so after a mid-turn compaction the meter recovers.
        usage = message.get("usage") or None
        nudge_decision.observe(usage, settings.get("contextWindow"))
        _emit_context_usage(emit, chat_id, usage, settings)
        if tool_calls:
            messages.append({
                "role": "assistant",
                "content": content or None,
                "tool_calls": tool_calls,
            })
            _add("assistant", content, tool_calls=tool_calls, usage=usage)
            # The batch executor (extracted module) runs the whole
            # batch; ``state_box`` carries the compaction list the
            # executor may have refreshed mid-batch.
            try:
                outcome = run_batch(tool_calls)
            except TurnCancelled as exc:
                # Cancel-path persistence: every announced call the
                # batch never answered gets a durable interruption
                # placeholder before the exception leaves the turn.
                _persist_cancellations(exc)
                raise
            # The executor may have refreshed the compaction cell
            # mid-batch (a compact call); carry it into the loop's
            # nudge check and any API-view rebuild.
            compactions = state_box["compactions"]
            if outcome.get("stopped"):
                # The ladder hit the chat stop threshold: end the turn
                # with an explanatory message instead of looping.
                emit("turn_completed", {"chatId": chat_id})
                return {"reply": outcome["reply"]}
            if outcome.get("parked"):
                # Parking: the turn parked on a parkable call — end it
                # without another model call. The waiting state is
                # detectable from the history shape; the delivery (watch
                # dispatcher or subagent batch delivery) resumes the
                # chat when the wait ends. The parked events go out on
                # the chat's channel so the client shows the waiting
                # banner without a refetch (``subagent_parked`` /
                # ``watch_parked``). The bus may drop slow subscribers;
                # a missed event is a DELIBERATELY accepted gap — the
                # banner returns on the next chat open / reconnect
                # refetch, and a send attempt still gets the server's
                # 409. Do not "fix" it with a backstop refetch without a
                # deliberate decision. A failed publish must never break
                # the turn: the reconnect/open refetch is the recovery
                # path, so the park continues regardless.
                for event_name, payload in _parked_events(chat_id, history):
                    try:
                        emit(event_name, payload)
                    except Exception:  # noqa: BLE001 - a hint is not the turn
                        logger.debug(
                            "%s publish failed for chat %s",
                            event_name, chat_id, exc_info=True)
                emit("turn_completed", {"chatId": chat_id})
                return {"reply": "", "parked": True}
            # The second mid-turn injection boundary: the whole batch's
            # results are persisted (all calls, including batched ones)
            # — the only well-formed moment after an assistant message
            # with tool calls. Skipped for a parked turn, same as the
            # loop-top boundary.
            if (drain_queued is not None
                    and not dangling_parkable_calls(history)):
                if _inject_queued():
                    _rebind_api_view()
            reflection = outcome.get("reflection")
            if reflection:
                reflection_text = chat_reflection_message(
                    reflection[0], target=reflection[1])
                messages.append({"role": "user", "content": reflection_text})
                _add("user", reflection_text)
            continue
        reply = content
        break

    _add("assistant", reply, usage=usage)
    emit("turn_completed", {"chatId": chat_id})
    return {"reply": reply}

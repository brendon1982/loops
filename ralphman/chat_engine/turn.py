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
from pathlib import Path

# The Ralph loop package and the tools registries live in the workspace root
# (the parent of ralphman/); make them importable when the server runs.
# ``chat_engine/`` is one level deeper than the former single module, so the
# workspace root is three levels up from this file.
_WORKSPACE_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _WORKSPACE_ROOT not in sys.path:
    sys.path.insert(0, _WORKSPACE_ROOT)

from .context import (
    CHAT_DUPLICATE_BLOCK_AT,
    CHAT_DUPLICATE_STOP_AT_DEFAULT,
    CHAT_DUPLICATE_WARN_AT,
    TurnCancelled,
    _dangling_watch_calls,
    api_key_from_env,
    build_chat_messages,
    resolve_chat_context,
)
from .tool_batch import make_batch_executor
from .tools_fn import (
    _compact_nudge_text,
    _compactable_tool_call_ids,
    _emit_context_usage,
    _load_compactions,
    _make_tool_kwargs,
)

from shared.context_pressure import NudgeDecision

from tools.chat_registry import TOOLS as _CHAT_TOOL_SPECS

logger = logging.getLogger("ralphman.chat_engine.turn")


def _watch_parked_payload(chat_id: str, history: list[dict]) -> dict:
    """The ``watch_parked`` payload: what the parked turn is waiting for.

    Reads the dangling watch call from the persisted history (the same
    shape :mod:`chat_api_watch`'s pending guard uses) and parses its
    arguments into structured fields the client can render. Degrades
    gracefully: an unreadable history or unparseable arguments yield
    placeholder values — the park itself already happened, and the
    banner must not lose the event over metadata.
    """
    payload = {"chatId": chat_id, "name": "watch", "target": "?",
               "until": "?"}
    try:
        dangling = _dangling_watch_calls(history)
    except Exception:  # noqa: BLE001 - metadata must never break the park
        logger.debug("watch-parked inspection failed for chat %s",
                     chat_id, exc_info=True)
        return payload
    if not dangling:
        return payload
    call = dangling[0]
    function = call.get("function") or {}
    payload["name"] = function.get("name", "watch")
    try:
        arguments = json.loads(function.get("arguments") or "{}")
    except (TypeError, ValueError):
        arguments = {}
    if isinstance(arguments, dict):
        payload["target"] = (arguments.get("goal_id")
                             or arguments.get("feature_id") or "?")
        payload["until"] = (arguments.get("until") or "?")
    return payload


def _resolve_turn_workspace(store, chat_id: str, workspace) -> Path:
    """The turn's effective workspace: the chat's scope when it holds.

    The chat's ``scoped_root`` is re-read through the store at every
    turn start — the same freshness pattern as the guidance section —
    so a scope swap takes effect on the NEXT turn without a restart
    (``set_workspace_scope`` only writes the column; mid-turn tool
    calls keep the scope this turn resolved with).

    ``NULL`` scope (or no ``get_scoped_root`` seam) keeps ``workspace``
    exactly as passed — the caller's server default. A non-NULL scope
    replaces it ONLY while the directory still exists; a stale path
    degrades gracefully back to the server default, logged at debug.

    The scope is not a sandbox: it moves the roots the file/code tools
    and ``run_command`` resolve against (requirement 2 — the effective
    scope flows through the SAME workspace parameter), while board/goal
    tools resolve their own server-side paths and are unaffected.
    """
    path = Path(workspace)
    getter = getattr(store, "get_scoped_root", None)
    if getter is None:
        return path
    try:
        scoped_root = getter(chat_id)
    except Exception:  # noqa: BLE001 - scope read must never break a turn
        logger.debug("scoped_root read failed for chat %s; using %s",
                     chat_id, path, exc_info=True)
        return path
    if not scoped_root:
        return path
    candidate = Path(scoped_root)
    if candidate.is_dir():
        return candidate
    # Settled: staleness stays out of the chat; the debug log records it.
    logger.debug(
        "chat %s scope %s no longer exists; falling back to %s",
        chat_id, scoped_root, path)
    return path


def run_chat_turn(*, store, chat_id: str, user_text: str, settings: dict,
                  workspace, shell, shell_kind: str, command_timeout: float,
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

    ``chat_fn`` defaults to ``shared.api_router.chat`` and is called with
    the provider-gated tool list from ``tools.chat_registry.tools_for``
    (core + board tools; capability-gated tools like ``read_image`` appear
    only when the provider supports them). It can be replaced in tests.
    Returns the
    assistant reply text.

    ``emit(event_type, payload)`` is called for every lifecycle event
    (``turn_started``, ``message``, ``turn_completed``, ``turn_cancelled``,
    ``turn_error``) plus ``duplicate_warning`` / ``duplicate_blocked`` when
    the duplicate ladder trips; ``message`` events carry the stored message
    (with its ``seq``). ``should_cancel()`` is checked at the loop top and
    between tool calls; when it returns True the turn stops and raises
    :class:`TurnCancelled`. A ``cancel_check`` callable is passed to tool
    execution so in-flight ``run_command`` subprocesses are killed.

    Repeated identical tool calls within one turn are detected by the
    duplicate ladder (warn at 2, block at 3, stop at ``duplicate_stop_at``,
    default 8). Duplicate state is per-turn only: the same command in a
    later turn is never blocked. ``duplicate_detection_enabled`` is the
    kill switch: when False the ladder never trips, so the turn emits no
    duplicate warning, block, reflection, or stop reply.

    ``user_messages`` is the batch-delivery seam: a list of
    ``{"text": str, "attachments": list|None}`` dicts persisted as
    distinct user messages in order before the model loop runs (one
    turn fed by several user messages — the queue dispatcher drains
    the whole queue into one turn through it). It replaces
    ``user_text``/``user_attachments`` when given; neither of those
    may also be set (a ``ValueError`` guards the misuse).

    ``drain_queued()`` is the mid-turn injection seam: called at the
    loop top and after every complete tool-batch loop (the only
    well-formed points — a user message must never land between an
    assistant message with pending tool calls and its results). Each
    returned record is persisted as its own user message in
    insertion order through the same ``_add`` path as every other
    message. It is injected, never imported: the engine cannot reach
    the queue dispatcher directly without a circular import. Default
    None — nothing is ever injected mid-turn.

    ``clear_stop_flag()`` runs once before any injected message is
    persisted: the injection counts as "the user has spoken" and
    clears the chat's stop flag at injection time, the same rule the
    dispatch-time clear follows. Default None — the stop flag is
    left alone.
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
        search_line_max_chars=search_line_max_chars)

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
    # only when the provider accepts images in tool results.
    chat_tools = tools_for(provider_caps)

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

    def _inject_queued() -> int:
        """Deliver one batch of mid-turn queued messages. True if any.

        Runs ONLY at the well-formed points (loop top after the
        cancel check, after a complete tool batch): the queue is
        drained, the stop flag cleared once for the whole batch, and
        every record persisted as its own user message in insertion
        order — reaching the bus and the live transcript through the
        engine's ``_add`` path.
        """
        items = drain_queued() or []
        if not items:
            return False
        if clear_stop_flag is not None:
            clear_stop_flag()
        for item in items:
            _add("user", item.get("text"),
                 attachments=item.get("attachments"))
        return True

    base_url = str(settings.get("baseUrl", "")).rstrip("/")
    # An empty model is fine: ``shared.api_client.chat`` resolves the
    # endpoint's first model (cached per base_url) and raises
    # ``ModelResolutionError`` when none is available.
    model = str(settings.get("model") or "")

    emit("turn_started", {"chatId": chat_id})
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
        # the user path is blocked upstream (``chat_api.send_chat_message``
        # rejects while a watch is pending), so no placeholder is ever
        # needed here. A resume turn runs from the persisted history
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
    messages = build_chat_messages(
        history, settings, chat_context=chat_context,
        compactions=compactions, strip_compacted=True,
        workspace=workspace, tool_specs=_CHAT_TOOL_SPECS)

    # The context-pressure nudge state is driven by the shared
    # nudge-decision helper: it tracks the last known percent (from the
    # most recent model call that carried usable usage), enforces the
    # ``compactAtPercent`` threshold, and keeps the nudge to at most
    # once per turn.
    nudge_decision = NudgeDecision()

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
            workspace=workspace, tool_specs=_CHAT_TOOL_SPECS)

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
            emit("turn_cancelled", {"chatId": chat_id})
            raise TurnCancelled("Turn cancelled.")
        # Mid-turn injection boundary: queued messages picked up at the
        # loop top (next to the cancel check) land BEFORE the model
        # call; a history whose last turn parked on a watch call is
        # exempt — a parked turn defers like end-of-turn dispatch
        # does, and the messages stay queued for the resume turn.
        if drain_queued is not None and not _dangling_watch_calls(history):
            if _inject_queued():
                history = store.list_messages(chat_id)
                messages = build_chat_messages(
                    history, settings, chat_context=chat_context,
                    compactions=compactions, strip_compacted=True,
                    workspace=workspace, tool_specs=_CHAT_TOOL_SPECS)
        # Advisory nudge toward the compact tool when the last known
        # context pressure reached ``compactAtPercent``: at most once
        # per turn, skipped when nothing is compactable. Injected as a
        # user-style message into the API list and the transcript (so
        # the user sees why); the model decides whether to compact —
        # the engine never force-compacts.
        if (_compactable_tool_call_ids(history, compactions)
                and nudge_decision.should_nudge(history, settings)):
            # The chat supplies its own wording (the shared helper's
            # generic text is not the chat's contract); the shared
            # helper owns the guard, threshold, and tracking.
            nudge_text = _compact_nudge_text(nudge_decision.last_percent)
            messages.append({"role": "user", "content": nudge_text})
            _add("user", nudge_text)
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
            outcome = run_batch(tool_calls)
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
                # Watch parking: the turn parked on a watch call — end
                # it without another model call. The waiting state is
                # detectable from the history shape (the dangling
                # watch call); the dispatcher resumes the chat when
                # the watch fires. ``watch_parked`` goes out on the
                # chat's channel first so the client shows the waiting
                # banner without a refetch. The bus may drop slow
                # subscribers (queue overflow); a missed event is a
                # DELIBERATELY accepted gap — the banner then returns
                # on the next chat open / reconnect refetch, and a send
                # attempt still gets the server's 409. Do not "fix" it
                # with a backstop refetch without a deliberate decision.
                # A failed publish must never break the turn: the
                # banner is a hint (the reconnect/open refetch is the
                # recovery path), so the park continues regardless.
                try:
                    emit("watch_parked", _watch_parked_payload(
                        chat_id, history))
                except Exception:  # noqa: BLE001 - a hint is not the turn
                    logger.debug("watch_parked publish failed for chat %s",
                                 chat_id, exc_info=True)
                emit("turn_completed", {"chatId": chat_id})
                return {"reply": "", "parked": True}
            # The second mid-turn injection boundary: the whole batch's
            # results are persisted (all calls, including batched ones)
            # — the only well-formed moment after an assistant message
            # with tool calls. Skipped for a parked turn (a watch call
            # in this batch leaves the history dangling; the messages
            # wait for the resume turn, same as end-of-turn dispatch).
            if (drain_queued is not None
                    and not _dangling_watch_calls(history)):
                if _inject_queued():
                    history = store.list_messages(chat_id)
                    messages = build_chat_messages(
                        history, settings, chat_context=chat_context,
                        compactions=compactions, strip_compacted=True,
                        workspace=workspace, tool_specs=_CHAT_TOOL_SPECS)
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

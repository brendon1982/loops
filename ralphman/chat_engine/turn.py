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
from .length_retry import (  # noqa: F401 - re-exported via this module
    LENGTH_RETRY_MAX,
    append_length_nudge,
    should_retry_truncation,
    warn_length_truncation,
)
from .overflow_guard import (
    ContextOverflow,
    TurnOverflowGuard,
)
from .context_stats_fn import context_stats_result
from .repair import repair_orphan_tool_calls
from .turn_wiring import make_turn_wiring
from .tool_batch import make_batch_executor
from .tools_fn import (  # noqa: F401 - re-exported via this module

    _compact_nudge_text,
    _compactable_tool_call_ids,
    _emit_context_usage,
    _load_compactions,
    _make_tool_kwargs,
    _maybe_nudge_compact,
    build_turn_tool_specs,
    make_nudge_rearm_cell,
)

# The model loop (one round-driver call at the end of ``run_chat_turn``)
# lives in :mod:`ralphman.chat_engine.turn_loop` (extracted to keep this
# module under the file-size guardrail).
from .turn_loop import run_turn_model_loop

from shared.context_pressure import NudgeDecision

from tools.chat_registry import TOOLS as _CHAT_TOOL_SPECS

# _resolve_turn_workspace (the per-turn scope resolution) lives in
# :mod:`ralphman.chat_engine.scope`; re-exported here so the existing
# ``from chat_engine.turn import _resolve_turn_workspace`` call sites
# keep working.
from .scope import _resolve_turn_workspace  # noqa: F401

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
                  clear_stop_flag=None,
                  set_mode=None) -> dict:
    """Run one chat turn: user message, model turns, tool execution.

    ``chat_fn`` defaults to ``shared.api_router.chat`` with the
    provider-gated tool list (``tools.chat_registry.tools_for``) and can
    be replaced in tests. Every lifecycle event (``turn_started``,
    ``message``, ``turn_completed``, ``turn_cancelled``, ``turn_error``,
    plus the duplicate-ladder events) goes out through ``emit``. So do
    the ``turn_status`` phase events the client's two-mode placeholder
    keys on: ``{"mode": "thinking"}`` before every model call (the API
    client is non-streaming, so "in flight" IS the semantics) and
    ``{"mode": "executing"}`` per tool call (emitted by the batch
    executor, :mod:`chat_engine.tool_batch`). ``set_mode(mode)`` (optional)
    mirrors each phase into the caller's own state right next to the
    event — the production caller feeds it the turn manager, so a chat
    opened mid-turn reads the current mode from its record instead of
    waiting for the next phase event. Default None: the turn emits the
    events only.
    ``should_cancel()`` is checked at the loop top and between tool
    calls — a True there stops the turn and raises
    :class:`TurnCancelled` (a ``cancel_check`` callable kills
    in-flight subprocesses). A cancel landing mid batch persists an
    interruption placeholder for every unanswered announced call, so
    the stored transcript stays well-formed.

    Before the first model call the turn-start orphan guard runs
    (:func:`chat_engine.repair.repair_orphan_tool_calls`): dangling
    non-watch tool calls left by a cancelled or crashed batch are
    answered with placeholder results so the API view stays
    well-formed. Watch calls are the parking signal and are never
    repaired here. Repeated identical tool calls within one turn are
    detected by the duplicate ladder (warn at 2, block at 3, stop at
    ``duplicate_stop_at``, default 8); the state is per-turn only and
    ``duplicate_detection_enabled`` is the kill switch.

    The context window is guarded around every model call (see
    :mod:`chat_engine.overflow_guard`): a request that provably exceeds
    the window fails the turn with the legible
    :class:`~chat_engine.overflow_guard.ContextOverflow` message (the
    turn worker surfaces it as ``turn_error``) before any call is made,
    and a provider context-exceeded 400 becomes the same failure. No
    automatic recovery is attempted; the stored transcript is never
    touched.

    ``user_messages`` is the batch-delivery seam: a list of
    ``{"text": str, "attachments": list|None}`` dicts persisted as
    distinct user messages in order before the model loop runs. It
    replaces ``user_text``/``user_attachments`` when given; neither of
    those may also be set (a ``ValueError`` guards the misuse).

    ``drain_queued()`` is the mid-turn injection seam, called only at
    the well-formed points (loop top, after a complete tool batch) —
    a user message must never land between an assistant message with
    pending tool calls and its results. Each returned record is
    persisted as its own user message and publishes a
    ``queue_removed`` event (per row id); ``clear_stop_flag()`` runs
    once before any injected message is persisted. Both default None:
    nothing is injected mid-turn and the stop flag is left alone.
    """
    from functools import partial

    from shared import api_router
    from shared.duplicates import DuplicateThresholds
    # The turn's effective workspace: the chat's ``scoped_root`` when
    # set and still existing, else the caller-passed server default
    # (re-read every turn, see ``_resolve_turn_workspace``). Everything
    # downstream flows from this single parameter.
    workspace = _resolve_turn_workspace(store, chat_id, workspace)
    # The turn's compact mode, resolved once here: the tool spec swap
    # (below) and the per-call tool kwargs' compact payload all describe
    # this same mode.
    compact_mode = resolve_compact_mode(settings)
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
        # The compact payload describes the view this turn's mode
        # builds (the live-event parity contract), so the turn's
        # resolved mode rides into the per-call kwargs.
        compact_mode=compact_mode,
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
    # Whether this provider's dialect accepts images in tool results;
    # when off, image payloads are dropped from the API view and the
    # persisted message (debug-logged). Duplicate state: per-turn only.
    provider_caps = capabilities_for(settings.get("provider"))
    tool_result_images = provider_caps.tool_result_images
    # The offered tool list: see :func:`tools_fn.build_turn_tool_specs`.
    chat_tools = build_turn_tool_specs(
        provider_caps, shell_label=shell_label, shell=shell,
        shell_kind=shell_kind, compact_mode=compact_mode,
        compact_summary_max_chars=compact_summary_max_chars,
        settings=settings)

    duplicate_states: dict = {}
    if api_key is None:
        api_key = api_key_from_env()
    if emit is None:
        emit = lambda event_type, payload: None  # noqa: E731
    if should_cancel is None:
        should_cancel = lambda: False  # noqa: E731

    # The per-turn wiring closures (message persistence, cancel-path
    # placeholder persistence, mid-turn queue injection) live in
    # :mod:`chat_engine.turn_wiring` (extracted to keep this module
    # under the file-size guardrail); bound once for this turn.
    _add, _persist_cancellations, _inject_queued = make_turn_wiring(
        store, chat_id, emit,
        drain_queued=drain_queued, clear_stop_flag=clear_stop_flag)

    base_url = str(settings.get("baseUrl", "")).rstrip("/")
    # An empty model is fine: ``shared.api_client.chat`` resolves the
    # endpoint's first model and raises ``ModelResolutionError`` when
    # none is available.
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
        # Watch parking: a chat with a dangling watch call is parked;
        # the only paths that could wedge a user message between the
        # call and its result are blocked while parked, so no
        # placeholder is ever needed here. A resume turn runs from the
        # persisted history only (the dispatcher-appended result is
        # already stored): no user text is appended.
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

    # The shared nudge-decision helper tracks the last known prompt
    # tokens against the token budget (window minus this turn's cap
    # minus the reserve): one nudge per segment, re-armed on compact.
    nudge_decision = NudgeDecision()
    nudge_cell["nudge"] = nudge_decision

    # The context-overflow guard drives the pre-flight estimate and
    # the reactive catch around each model call (extracted module; see
    # :mod:`chat_engine.overflow_guard`). It rides the turn's nudge
    # decision for the usage anchor.
    overflow_guard = TurnOverflowGuard(nudge_decision, messages)

    # The compaction cell is SHARED with the batch executor: a compact
    # call mid-batch refreshes it in place; every API-view rebuild reads
    # it — one dict, not two. It seeds the turn's initial ``compactions``
    # binding (the loop module re-reads it after each batch).
    state_box = {"compactions": compactions}

    # The ``context_window_stats`` dispatch: built against the SAME
    # guard instance (its estimate marker anchors the figure), so the
    # tool's estimate can never disagree with the pre-flight check.
    _stats_fn = partial(context_stats_result,
                        nudge_decision=nudge_decision,
                        settings=settings, max_tokens=max_tokens,
                        messages=messages)

    def _stats_result():
        return _stats_fn(observed_len=overflow_guard.observed_len)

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
        context_stats_fn=_stats_result,
        should_cancel=should_cancel,
        refresh_history=_refresh_history,
        rebuild_messages=_rebuild_messages, state_box=state_box,
        set_mode=set_mode)

    # The model loop (cancel checks, injection boundaries, pre-flight,
    # model call, batch dispatch, length-retry, completion) lives in
    # :mod:`chat_engine.turn_loop` (extracted to keep this module under
    # the file-size guardrail); setup above, one round-driver call here.
    return run_turn_model_loop(
        chat_id=chat_id, store=store, should_cancel=should_cancel,
        drain_queued=drain_queued, add_message=_add,
        persist_cancellations=_persist_cancellations,
        inject_queued=_inject_queued,
        messages=messages, history=history, state_box=state_box,
        nudge_decision=nudge_decision, overflow_guard=overflow_guard,
        run_batch=run_batch, rebind_api_view=_rebind_api_view,
        settings=settings, max_tokens=max_tokens, chat_fn=chat_fn,
        api_key=api_key, model=model, base_url=base_url,
        chat_tools=chat_tools, emit=emit, set_mode=set_mode)

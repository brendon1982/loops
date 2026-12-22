#!/usr/bin/env python3
"""Chat engine package: runs chat turns against the OpenAI-compatible API.

The former single module ``ralphman/chat_engine.py`` was split into:

* :mod:`ralphman.chat_engine.context` — prompt constants,
  :func:`chat_system_prompt`, :func:`api_key_from_env`,
  :func:`stripped_tool_call_ids`, :func:`build_chat_messages`, and
  the watch/context-resolution helpers;
* :mod:`ralphman.chat_engine.cancel` — :class:`TurnCancelled`, the
  cancel-context exception carrying the interrupted tool-call ids;
* :mod:`ralphman.chat_engine.repair` — the turn-start orphan guard.
* :mod:`ralphman.chat_engine.scope` — the per-turn workspace scope
  resolution (``scoped_root`` freshness);
* :mod:`ralphman.chat_engine.watch` — the ``watch_parked`` event
  payload built from the parked turn's history;
* :mod:`ralphman.chat_engine.tools_fn` — the per-turn tool-callable
  factories (:func:`_make_chat_rename_fn`, :func:`_make_workspace_scope_fn`,
:func:`_make_compact_fn`) and
  the compaction/context-usage helpers;
* :mod:`ralphman.chat_engine.length_retry` — token-cap truncation
  detection and the bounded retry nudge;
* :mod:`ralphman.chat_engine.turn` — :func:`run_chat_turn`.

This package re-exports the public surface so existing
``import chat_engine`` / ``from chat_engine import ...`` consumers keep
working unchanged.
"""

from .context import (
    CHAT_DUPLICATE_BLOCK_AT,
    CHAT_DUPLICATE_STOP_AT_DEFAULT,
    CHAT_DUPLICATE_WARN_AT,
    CHAT_SYSTEM_PROMPT,
    COMPACT_AT_PERCENT_DEFAULT,
    BOARD_GUIDANCE_NOTE,
    BULK_KILL_NOTE,
    COMPACT_NUDGE_TEXT,
    COMPACT_TOOL_NOTE,
    COMPACT_TOOL_NOTE_PLACEHOLDER,
    COMPACT_TOOL_NOTE_TRUNCATE,
    PLACEHOLDER_CONTENT,
    STOPPED_DUPLICATE_REPLY,
    SUBAGENT_NOTE,
    TurnCancelled,
    api_key_from_env,
    build_chat_messages,
    build_workspace_note,
    chat_system_prompt,
    resolve_chat_context,
    resolve_compact_mode,
    build_guidance_section,
    stripped_tool_call_ids,
)
from .tools_fn import (
    _compact_nudge_text,
    _compactable_tool_call_ids,
    _emit_context_usage,
    _load_compactions,
    _make_chat_rename_fn,
    _maybe_nudge_compact,
    _make_compact_fn,
    _make_workspace_scope_fn,
    _resolve_compact_at_percent,
    make_nudge_rearm_cell,
)
from .length_retry import (
    LENGTH_RETRY_MAX,
    LENGTH_RETRY_NUDGE_TEXT,
    length_retry_text,
)
from .turn import run_chat_turn

__all__ = [
    "BOARD_GUIDANCE_NOTE",
    "BULK_KILL_NOTE",
    "CHAT_DUPLICATE_BLOCK_AT",
    "CHAT_DUPLICATE_STOP_AT_DEFAULT",
    "CHAT_DUPLICATE_WARN_AT",
    "CHAT_SYSTEM_PROMPT",
    "COMPACT_AT_PERCENT_DEFAULT",
    "COMPACT_NUDGE_TEXT",
    "COMPACT_TOOL_NOTE",
    "COMPACT_TOOL_NOTE_PLACEHOLDER",
    "COMPACT_TOOL_NOTE_TRUNCATE",
    "LENGTH_RETRY_MAX",
    "LENGTH_RETRY_NUDGE_TEXT",
    "PLACEHOLDER_CONTENT",
    "STOPPED_DUPLICATE_REPLY",
    "SUBAGENT_NOTE",
    "TurnCancelled",
    "_compact_nudge_text",
    "_compactable_tool_call_ids",
    "_emit_context_usage",
    "_load_compactions",
    "_maybe_nudge_compact",
    "_make_chat_rename_fn",
    "_make_compact_fn",
    "_make_workspace_scope_fn",
    "_resolve_compact_at_percent",
    "length_retry_text",
    "make_nudge_rearm_cell",
    "api_key_from_env",
    "build_chat_messages",
    "build_guidance_section",
    "build_workspace_note",
    "chat_system_prompt",
    "resolve_chat_context",
    "resolve_compact_mode",
    "run_chat_turn",
    "stripped_tool_call_ids",
]

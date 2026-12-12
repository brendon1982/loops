#!/usr/bin/env python3
"""Chat engine package: runs chat turns against the OpenAI-compatible API.

The former single module ``ralphman/chat_engine.py`` was split into:

* :mod:`ralphman.chat_engine.context` — prompt constants,
  :func:`chat_system_prompt`, :func:`api_key_from_env`,
  :func:`stripped_tool_call_ids`, :func:`build_chat_messages`,
  :class:`TurnCancelled`, and the watch/context-resolution helpers;
* :mod:`ralphman.chat_engine.tools_fn` — the per-turn tool-callable
  factories (:func:`_make_chat_rename_fn`, :func:`_make_compact_fn`) and
  the compaction/context-usage helpers;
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
    COMPACT_NUDGE_TEXT,
    COMPACT_TOOL_NOTE,
    STOPPED_DUPLICATE_REPLY,
    TurnCancelled,
    api_key_from_env,
    build_chat_messages,
    chat_system_prompt,
    inject_watch_placeholder,
    resolve_chat_context,
    build_guidance_section,
    stripped_tool_call_ids,
    watch_placeholder_text,
)
from .tools_fn import (
    _compact_nudge_text,
    _compactable_tool_call_ids,
    _emit_context_usage,
    _load_compactions,
    _make_chat_rename_fn,
    _make_compact_fn,
    _resolve_compact_at_percent,
)
from .turn import run_chat_turn

__all__ = [
    "CHAT_SYSTEM_PROMPT",
    "COMPACT_TOOL_NOTE",
    "COMPACT_NUDGE_TEXT",
    "COMPACT_AT_PERCENT_DEFAULT",
    "CHAT_DUPLICATE_WARN_AT",
    "CHAT_DUPLICATE_BLOCK_AT",
    "CHAT_DUPLICATE_STOP_AT_DEFAULT",
    "STOPPED_DUPLICATE_REPLY",
    "TurnCancelled",
    "chat_system_prompt",
    "build_guidance_section",
    "api_key_from_env",
    "stripped_tool_call_ids",
    "build_chat_messages",
    "inject_watch_placeholder",
    "resolve_chat_context",
    "watch_placeholder_text",
    "run_chat_turn",
    "_make_chat_rename_fn",
    "_make_compact_fn",
    "_compactable_tool_call_ids",
    "_compact_nudge_text",
    "_resolve_compact_at_percent",
    "_load_compactions",
    "_emit_context_usage",
]

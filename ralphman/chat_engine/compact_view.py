#!/usr/bin/env python3
"""The API view of stored chat messages: compaction modes and message
translation.

The view-building primitives :mod:`ralphman.chat_engine.context` uses
to turn stored transcript rows into API messages: the compact-mode
constants and resolver (:data:`COMPACT_MODE_STRIP`,
:data:`PLACEHOLDER_CONTENT`, :func:`resolve_compact_mode`), the
compacted-id helpers (:func:`stripped_tool_call_ids`,
:func:`_is_compacted_tool`), the attachment translation
(:func:`_api_content`), and the newest-attachment lookup
(:func:`newest_attachment_seq`). Extracted from
:mod:`ralphman.chat_engine.context` so the message builder and the
view primitives live in separate, cohesive modules; ``context``
re-exports every name here so existing
``from ...chat_engine.context import X`` call sites keep working.
"""

from __future__ import annotations

#: The compaction API-view modes: ``"strip"`` omits the compacted
#: tool results and the assistant groups that issued them; ``"placeholder"``
#: keeps every message in place and swaps each stripped tool result's
#: content for a pointer placeholder (the summary is NOT copied into
#: the rows — it survives once in the compact tool call's own
#: arguments and result); ``"truncate"`` drops every message before
#: the latest compact tool call from the API view (the call, its
#: summary result, and everything after them survive verbatim —
#: images included in the drop). Resolved from the ``compactMode``
#: setting; missing/malformed values resolve to :data:`COMPACT_MODE_STRIP`.
COMPACT_MODE_STRIP = "strip"
COMPACT_MODE_PLACEHOLDER = "placeholder"
COMPACT_MODE_TRUNCATE = "truncate"

#: The pointer content a placeholder-mode tool result carries. A
#: pointer, not a carrier: it deliberately does NOT embed the summary
#: (the summary already survives once in the compact tool call's own
#: arguments and result, which are never placeholdered).
PLACEHOLDER_CONTENT = (
    "[Earlier tool result replaced by compaction. "
    "See the compact tool call's summary.]"
)


def resolve_compact_mode(settings) -> str:
    """Return the resolved ``compactMode``: ``"strip"``, ``"placeholder"``,
    or ``"truncate"``.

    Only the exact strings ``"placeholder"`` and ``"truncate"`` select
    their views; missing, malformed, or any other value resolves to
    :data:`COMPACT_MODE_STRIP` so behavior with an unset or broken
    setting is exactly today's strip mode. The engine must never break
    a turn over a settings value.
    """
    value = (settings or {}).get("compactMode")
    if isinstance(value, str):
        stripped = value.strip()
        if stripped == COMPACT_MODE_PLACEHOLDER:
            return COMPACT_MODE_PLACEHOLDER
        if stripped == COMPACT_MODE_TRUNCATE:
            return COMPACT_MODE_TRUNCATE
    return COMPACT_MODE_STRIP


def truncate_cutoff_seq(history: list, compactions) -> int:
    """The ``seq`` of the assistant message carrying the latest compact call.

    Truncate mode's cutoff: the API view drops every message with a
    smaller ``seq`` (user messages, assistant text, tool results,
    image parts ALL included) and keeps the compact call's assistant
    message, its result, and everything after them verbatim.

    The latest compact call is the one carried by the assistant
    message with the highest ``seq`` among the messages whose
    ``tool_calls`` include a call named ``compact`` — the tool name in
    the stored call is the durable marker (the summary rides in the
    call's arguments; the compact call's own id is never in a
    compaction's stripped set, which holds tool RESULT ids). Returns
    ``None`` when no compact call is identifiable: the caller then
    keeps the plain view (nothing is dropped on a guess).
    """
    cutoff = None
    for message in history or []:
        if message.get("role") != "assistant":
            continue
        tool_calls = message.get("tool_calls") or []
        if not tool_calls:
            continue
        compact_call = False
        for call in tool_calls:
            name = (call.get("function") or {}).get("name")
            if name == "compact":
                compact_call = True
                break
        if compact_call:
            seq = message.get("seq")
            if seq is not None and (cutoff is None or seq > cutoff):
                cutoff = seq
    return cutoff


def _api_content(message: dict):
    """The API-view content for one stored message.

    A message with a non-empty ``attachments`` list becomes a multimodal
    content array: a ``{"type": "text", "text": ...}`` part for the
    message text (omitted when the text is empty) followed by one
    ``{"type": "image_url", "image_url": {"url": "data:<mime>;base64,<data>"}}``
    part per attachment. Messages without attachments keep their plain
    string content, unchanged.

    The builder is role-agnostic: user attachments (the multimodal user
    path) and tool attachments (a tool result's images, e.g. from
    ``read_image``) share this translation — the attachment dict shape
    (``{"name", "mime", "data"}``) is the same on both paths.
    """
    content = message.get("content") or ""
    attachments = message.get("attachments") or []
    if not attachments:
        return content
    parts = []
    if content:
        parts.append({"type": "text", "text": content})
    for attachment in attachments:
        parts.append({"type": "image_url",
                      "image_url": {"url": "data:%s;base64,%s"
                                     % (attachment.get("mime", ""),
                                        attachment.get("data", ""))}})
    return parts


def _is_compacted_tool(message, compacted: set) -> bool:
    """True when this stored message is a tool result in ``compacted``.

    Shared by both API-view modes: strip mode omits the row (rule 1),
    placeholder mode swaps its content for the pointer placeholder.
    """
    tool_call_id = message.get("tool_call_id")
    return (message.get("role") == "tool"
            and tool_call_id is not None
            and str(tool_call_id) in compacted)


def stripped_tool_call_ids(compactions) -> set:
    """Return the set of tool-call ids marked compacted by ``compactions``.

    ``compactions`` is the list of recorded compactions from
    :meth:`chats.ChatStore.list_compactions` (each a dict with a
    ``tool_call_ids`` list). Missing/empty input yields an empty set;
    malformed entries are skipped defensively.
    """
    ids = set()
    for compaction in compactions or []:
        try:
            tool_call_ids = compaction.get("tool_call_ids") or []
        except AttributeError:
            continue
        ids.update(str(t) for t in tool_call_ids)
    return ids


def newest_attachment_seq(history: list[dict]):
    """The ``seq`` of the newest user message carrying attachments.

    Returns ``None`` when no user message in *history* carries a
    non-empty ``attachments`` list. Shared by the API-view strip rule
    (:func:`build_chat_messages`), the chat record's ``compacted``
    flagging (``ralphman/chat_api.py``) and the compact tool's summary
    note (``ralphman/chat_engine/tools_fn.py``) so all three agree on
    which message keeps its images.
    """
    newest = None
    for message in history or []:
        if message.get("role") != "user":
            continue
        if not (message.get("attachments") or []):
            continue
        newest = message.get("seq")
    return newest

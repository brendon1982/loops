#!/usr/bin/env python3
"""The dropped-from-view derivation shared by flagging and live events.

ONE source of truth for "was this stored row — or this specific
``tool_calls`` entry — dropped from the API view" (the rules
:mod:`ralphman.chat_engine.context`'s ``build_chat_messages`` applies
per mode):

* :func:`compacted_dropped_view` computes the full dropped set for one
  history + compactions + mode, so the refetch flagging path
  (:func:`ralphman.chat_api._mark_compacted_messages`) and the live
  ``compaction_recorded`` publish site
  (:func:`ralphman.chat_engine.tools_fn._make_compact_fn`) consume the
  same derivation instead of hand-rolled rule copies that can drift.
* :func:`compaction_recorded_payload` builds the event payload — the
  recorded tool-result ids (the backward-compatible key) plus the
  additive dropped-set keys — through the shared derivation so the
  live flag set equals the refetch flag set.

The stored transcript is never touched by any of it: the derivation
describes the API view only.
"""

from __future__ import annotations

import logging

from .compact_view import (
    COMPACT_MODE_PLACEHOLDER,
    COMPACT_MODE_TRUNCATE,
    _is_compacted_tool,
    newest_attachment_seq,
    stripped_tool_call_ids,
    truncate_cutoff_seq,
)


def compaction_recorded_payload(chat_id: str, ids, messages, compactions,
                                mode: str) -> dict:
    """Build the ``compaction_recorded`` payload for one compaction.

    ``ids`` are the tool-result ids just recorded (chronological);
    ``messages`` is the stored history AFTER the record exists;
    ``compactions`` is the recorded compaction list AFTER the record
    exists; ``mode`` is the resolved compact mode. The payload carries the
    recorded ids under ``toolCallIds`` (the key existing consumers
    read) plus the additive dropped-set keys from
    :func:`compacted_dropped_view` (``compactMode``, ``droppedSeqs``,
    ``droppedToolCallIds``) — old consumers ignore the new keys.

    The dropped set covers every row the next refetch will flag, so
    live flagging marks exactly the rows the refetch marks. The
    derivation is best-effort: a failed lookup inside the helper
    yields the ids-only fallback (the pre-extension shape), which is
    still correct for the strip-mode tool-result marking the first
    key drives.
    """
    payload = {"chatId": chat_id, "toolCallIds": ids}
    try:
        dropped = compacted_dropped_view(messages, compactions, mode)
    except Exception:  # noqa: BLE001 - the derivation is defensive only
        # The record is stored and ``toolCallIds`` still drives the
        # strip-mode tool-result marking; log so a broken derivation
        # is diagnosable, and publish the ids-only (old) shape.
        logger = logging.getLogger("ralphman.chat-api")
        logger.debug("compaction_recorded: dropped-set derivation "
                     "failed for chat %s", chat_id, exc_info=True)
        return payload

    payload["compactMode"] = dropped["mode"]
    payload["droppedSeqs"] = dropped["seqs"]
    payload["droppedToolCallIds"] = dropped["toolCallIds"]
    return payload


def compacted_dropped_view(messages, compactions, mode: str) -> dict:
    """The rows/entries the API view drops for ``messages`` in ``mode``.

    The single derivation behind both flagging paths (refetch and
    live event). ``messages`` is the STORED history (every row, in
    order); ``compactions`` is the list of recorded compactions (see
    :meth:`chats.ChatStore.list_compactions`); ``mode`` is the
    resolved compact mode (see
    :func:`~ralphman.chat_engine.compact_view.resolve_compact_mode`).
    Returns:

    ``{"mode", "seqs", "toolCallIds", "fullyDroppedAssistantSeqs"}``

    * ``seqs``: the COMPLETE flag set — every row's ``seq`` the UI
      should mark. Strip mode: stripped tool results, assistants whose
      ``tool_calls`` entries were all dropped (with or without
      surviving content — the entries themselves are gone from the
      view), and image-stripped user messages; placeholder mode:
      placeholdered tool results and image-stripped user messages;
      truncate mode: every row with a ``seq`` below the cutoff.
      Messages without a ``seq`` cannot be ordered against the cutoff
      and are never dropped.
    * ``toolCallIds``: tool-result ids of the dropped tool rows,
      PLUS the ids of the assistant ``tool_calls`` entries the view
      edits out (strip mode only — placeholder keeps them intact).
    * ``fullyDroppedAssistantSeqs``: the subset of ``seqs`` naming
      strip-mode assistant messages whose ``tool_calls`` entries were
      ALL dropped (they carry the marker on the wrapper bubble).

    Empty input yields empty sets (no compactions: the plain view
    drops nothing).
    """
    mode = mode or "strip"
    if mode not in (COMPACT_MODE_PLACEHOLDER, COMPACT_MODE_TRUNCATE):
        mode = "strip"
    result = {"mode": mode, "seqs": [], "toolCallIds": [],
              "fullyDroppedAssistantSeqs": []}
    # No compaction recorded: the view drops nothing, so nothing is
    # flagged (the image-strip flag below is conservative — it fires
    # whenever a compaction EXISTS, even one that recorded zero tool
    # ids, mirroring the pre-shared-helper flagging rule).
    if not messages or not compactions:
        return result
    ids = stripped_tool_call_ids(compactions)
    if mode == COMPACT_MODE_TRUNCATE:
        cutoff = truncate_cutoff_seq(messages, compactions)
        if cutoff is None:
            return result
        for message in messages:
            seq = message.get("seq")
            if seq is not None and seq < cutoff:
                result["seqs"].append(seq)
        return result
    if mode == COMPACT_MODE_PLACEHOLDER:
        # Every message keeps its place; a compacted tool result is
        # placeholdered (its content dropped) and the image-strip rule
        # drops older users' image parts. Assistant entries survive,
        # so no assistant bubble is flagged.
        keep_seq = newest_attachment_seq(messages)
        for message in messages:
            if _is_compacted_tool(message, ids):
                result["seqs"].append(message.get("seq"))
                result["toolCallIds"].append(str(message["tool_call_id"]))
            elif (message.get("role") == "user"
                    and message.get("attachments")
                    and message.get("seq") != keep_seq):
                result["seqs"].append(message.get("seq"))
        return result
    # Strip mode: the tool rows drop, the image parts of every user
    # message except the newest-with-attachments drop, and the
    # assistant ``tool_calls`` entries pointing at the stripped results
    # are edited out (whole message omitted when the array empties and
    # its content is empty).
    keep_seq = newest_attachment_seq(messages)
    for message in messages:
        role = message.get("role")
        if _is_compacted_tool(message, ids):
            result["seqs"].append(message.get("seq"))
            result["toolCallIds"].append(str(message["tool_call_id"]))
        elif (role == "user" and message.get("attachments")
                and message.get("seq") != keep_seq):
            result["seqs"].append(message.get("seq"))
        elif role == "assistant" and message.get("tool_calls"):
            calls = message.get("tool_calls") or []
            dropped_calls = [str(call.get("id")) for call in calls
                             if str(call.get("id")) in ids]
            if dropped_calls:
                result["toolCallIds"].extend(dropped_calls)
                if len(dropped_calls) == len(calls):
                    # Every entry was edited out of the view: the
                    # bubble (or its surviving content-only form) is
                    # flagged. Partial drops never arise from the
                    # compact tool (it records every eligible id), but
                    # the rule stays entry-accurate if one ever does:
                    # a partially-dropped assistant is NOT flagged.
                    result["seqs"].append(message.get("seq"))
                    result["fullyDroppedAssistantSeqs"].append(
                        message.get("seq"))
    return result

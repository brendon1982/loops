"""The `compact` tool: model-chosen compaction with a summary (goal F2).

The model decides which earlier tool results are no longer needed and
calls ``compact(tool_call_ids=[...], summary="...")``. The tool never
deletes or modifies stored messages: it validates the selection and
records the compaction through goal F1's store API
(``chats.ChatStore.record_compaction``). Goal F3 wires the API view to
drop the recorded tool results; the summary rides in this tool's own
result message, anchored at the right point in the conversation.

Validation (the tool must never half-apply):

* every id must match a stored tool message in this chat — unknown ids
  are refused with the valid ids listed so the model self-corrects;
* ids already compacted are refused, listing what is still available;
* the most recent tool-result group (the current turn's in-flight
  results) cannot be selected — the model may still need them;
* the summary is capped (:data:`MAX_SUMMARY_CHARS`); an unbounded
  summary defeats the purpose of compaction.

Pure module: the tool function takes the current ``chat_id`` and a
``compact_fn`` callable (``compact(ids, summary) -> dict``) built per
turn from the turn's store by ``ralphman/chat_engine.py``; it never
imports the store itself. The dispatch branch in ``tools/core.py``
reports an error when the wiring is missing (the ``chat_rename``
pattern).

Registry isolation
------------------

The spec is registered in the chat registry
(:mod:`tools.chat_registry`) only — the loop registries
(``tools/loop_registry.py``, ``tools/loop_registry_v2.py``) must never
see it.
"""

from __future__ import annotations

TOOL_NAME = "compact"

#: Character cap on the summary. A few KB: the summary replaces the
#: stripped results, so it must stay small.
MAX_SUMMARY_CHARS = 4000


TOOL_SPEC = {
    "type": "function",
    "function": {
        "name": TOOL_NAME,
        "description": (
            "Compact the conversation: drop the listed earlier tool "
            "results from future context and replace them with your "
            "summary. Use it when older tool results are no longer "
            "needed and their content is captured in the summary. "
            "Pass the tool_call_ids of the results to strip (they "
            "appear as tool_call_id on earlier tool results) and a "
            "short summary of what they contained. The most recent "
            "tool results cannot be compacted — you may still need "
            "them. Nothing is deleted from storage; the stripped "
            "results are simply hidden from later context."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "tool_call_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "The tool_call_ids of the earlier tool results "
                        "to compact away."
                    ),
                },
                "summary": {
                    "type": "string",
                    "description": (
                        "A short summary (a few KB max) of what the "
                        "stripped results contained; it replaces them "
                        "in later context."
                    ),
                },
            },
            "required": ["tool_call_ids", "summary"],
        },
    },
}


def _format_ids(ids) -> str:
    """Format ids for an error message: short, comma-separated."""
    return ", ".join(str(t) for t in ids)


def compact(chat_id: str | None, compact_fn, arguments: dict) -> str:
    """Compact the selected tool results in the current chat.

    ``chat_id`` is the id of the chat the turn belongs to; ``compact_fn``
    is the wired callable ``compact(ids, summary) -> dict`` (the engine
    builds it from the turn's store: it validates the selection against
    the stored messages and records the compaction through goal F1's
    API). Returns a small confirmation result, or an ``error:`` string.
    """
    if chat_id is None or compact_fn is None:
        return ("error: compact is not available in this context "
                "(no chat wired)")
    raw_ids = arguments.get("tool_call_ids")
    if not isinstance(raw_ids, list) or not raw_ids:
        return ("error: compact requires 'tool_call_ids' as a non-empty "
                "array of tool result ids")
    ids = [str(t).strip() for t in raw_ids]
    if any(not t for t in ids):
        return "error: compact requires non-empty tool_call_id strings"
    if len(set(ids)) != len(ids):
        return ("error: compact received duplicate ids in "
                f"'tool_call_ids': {_format_ids(ids)}")
    summary = arguments.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        return "error: compact requires a non-empty 'summary' string"
    if len(summary) > MAX_SUMMARY_CHARS:
        return (f"error: summary is {len(summary)} characters; the cap is "
                f"{MAX_SUMMARY_CHARS}. Write a shorter summary.")
    try:
        record = compact_fn(ids, summary)
    except Exception as exc:  # noqa: BLE001 - never escape a tool
        return f"error: {type(exc).__name__}: {exc}"
    record = record or {}
    stripped_chars = int(record.get("stripped_chars") or 0)
    summary_chars = len(summary)
    saved = stripped_chars - summary_chars
    saved_note = (f" (~{saved} characters saved)" if saved > 0
                  else " (no net character savings)")
    return (f"compacted {len(ids)} tool result(s): {_format_ids(ids)}\n"
            f"summary: {summary}\n"
            f"{saved_note}")
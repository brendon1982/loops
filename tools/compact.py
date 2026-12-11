"""The `compact` tool: all-or-nothing compaction with a summary (goal C1).

The model calls ``compact(summary="...")`` with no id selection: the
engine strips **all** prior tool results except the most recent
tool-result group (the keep-recent guard from goal F2 stays) and
replaces everything stripped with the summary. The tool never deletes
or modifies stored messages: it records the compaction through goal
F1's store API (``chats.ChatStore.record_compaction``). Goal F3 wires
the API view to drop the recorded tool results; the summary rides in
this tool's own result message, anchored at the right point in the
conversation.

Why all-or-nothing: the model cannot see the tool_call_ids it would
need to select (they are API pairing metadata not surfaced back into
the model's context), so id selection is undrivable. Position-based
and content-based selection were considered and rejected as fragile.

Validation (the tool must never half-apply):

* the summary is required, non-empty, and capped
  (:data:`MAX_SUMMARY_CHARS`); an unbounded summary defeats the
  purpose of compaction;
* there must be at least one compactable tool-result group (i.e.
  something older than the keep-recent guard). If nothing is
  compactable the call is refused with an error result.

Pure module: the tool function takes the current ``chat_id`` and a
``compact_fn`` callable (``compact(summary) -> dict``) built per turn
from the turn's store by ``ralphman/chat_engine.py``; it never imports
the store itself. The dispatch branch in ``tools/core.py`` reports an
error when the wiring is missing (the ``chat_rename`` pattern).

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
            "Compact the conversation: drop all prior tool results "
            "from future context and replace them with your summary. "
            "The most recent tool results are kept — you may still "
            "need them. Nothing is deleted from storage; the stripped "
            "results are simply hidden from later context."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "summary": {
                    "type": "string",
                    "description": (
                        "A short summary (a few KB max) of what the "
                        "stripped results contained; it replaces them "
                        "in later context."
                    ),
                },
            },
            "required": ["summary"],
        },
    },
}


def compact(chat_id: str | None, compact_fn, arguments: dict) -> str:
    """Compact all prior tool results in the current chat.

    ``chat_id`` is the id of the chat the turn belongs to; ``compact_fn``
    is the wired callable ``compact(summary) -> dict`` (the engine
    builds it from the turn's store: it collects every eligible
    tool-result id — all stored tool messages except the most recent
    group — and records the compaction through goal F1's API). Returns
    a small confirmation result, or an ``error:`` string.
    """
    if chat_id is None or compact_fn is None:
        return ("error: compact is not available in this context "
                "(no chat wired)")
    summary = arguments.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        return "error: compact requires a non-empty 'summary' string"
    if len(summary) > MAX_SUMMARY_CHARS:
        return (f"error: summary is {len(summary)} characters; the cap is "
                f"{MAX_SUMMARY_CHARS}. Write a shorter summary.")
    try:
        record = compact_fn(summary)
    except Exception as exc:  # noqa: BLE001 - never escape a tool
        return f"error: {type(exc).__name__}: {exc}"
    record = record or {}
    ids = [str(t) for t in (record.get("tool_call_ids") or [])]
    stripped_chars = int(record.get("stripped_chars") or 0)
    summary_chars = len(summary)
    saved = stripped_chars - summary_chars
    saved_note = (f" (~{saved} characters saved)" if saved > 0
                  else " (no net character savings)")
    return (f"compacted {len(ids)} tool result(s)\n"
            f"summary: {summary}\n"
            f"{saved_note}")
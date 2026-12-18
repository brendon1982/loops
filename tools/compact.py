"""The `compact` tool: all-or-nothing compaction with a summary.

The model calls ``compact(summary="...")`` with no id selection: the
engine strips **all** prior tool results (every stored tool result not
already compacted — the old keep-recent guard was removed: a compact
may run at any point) and replaces everything stripped with
the summary. The tool never deletes
or modifies stored messages: it records the compaction through the
store API (``chats.ChatStore.record_compaction``). The API view is
wired to drop the recorded tool results; the summary rides in
this tool's own result message, anchored at the right point in the
conversation.

Why all-or-nothing: the model cannot see the tool_call_ids it would
need to select (they are API pairing metadata not surfaced back into
the model's context), so id selection is undrivable. Position-based
and content-based selection were considered and rejected as fragile.

The loop variant
------------------

The v2 loop (``ralphman/loop``) offers a loop-flavoured spec
(:data:`LOOP_COMPACT_TOOL_SPEC`): same ``summary`` parameter, a
description adapted to the loop context, and a wiring whose callable
operates on the iteration's in-memory message list (keep-recent
collapse via ``shared.context_pressure.collapse_tool_results``) instead
of the chat's store. The chat registry keeps :data:`TOOL_SPEC` and the
all-or-nothing semantics unchanged. The v1 loop registry
(``tools/loop_registry.py``) never sees either variant.

Validation (the tool must never half-apply):

* the summary is required, non-empty, and capped
  (:data:`MAX_SUMMARY_CHARS`); an unbounded summary defeats the
  purpose of compaction;
* there must be at least one compactable tool result (i.e. something
  not already compacted). If nothing is compactable the call is
  refused with an error result.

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

#: The v2 loop's compact tool name (the in-memory variant). The chat's
#: store-backed tool keeps the plain ``compact`` name; the loop's
#: registration is v2-only.
LOOP_TOOL_NAME = "compact"

#: Character cap on the summary. A few KB: the summary replaces the
#: stripped results, so it must stay small.
MAX_SUMMARY_CHARS = 8000


#: The description must match the engine's real strip rules exactly, or
#: the model compacts blind: every un-compacted tool result goes (no
#: keep-recent), the assistant messages that issued those calls go with
#: them unless they carry text content, and image parts from all
#: but the newest attachment-bearing user message are stripped from the
#: API view (see ``ralphman/chat_engine/context.py`` and
#: ``ralphman/chat_engine/tools_fn.py``). Because the dropped material
#: is gone from context, the summary must be self-contained, and
#: compacting early is safer than compacting late. The engine appends
#: its own one-line note about the stripped images to the stored
#: summary, so the description never asks the model to mention them.
TOOL_SPEC = {
    "type": "function",
    "function": {
        "name": TOOL_NAME,
        "description": (
            "Compact the conversation context. Nothing is deleted from "
            "storage: the user still sees the full transcript in the "
            "UI. But in every future model call, ALL prior tool "
            "results are dropped (all-or-nothing; there is no "
            "keep-recent), along with the assistant messages that "
            "issued those calls (unless they carry text content, "
            "which survives), and image parts of older user messages "
            "(only the newest message with images keeps its images). "
            "Your summary replaces everything dropped, "
            "so it must be self-contained: write into it anything you "
            "may still need later - file paths, decisions, test "
            "results, the current state of the work, errors - because "
            "after compaction that material is gone from context. "
            "Compact early rather than late: the sooner you do it, "
            "the less context you lose."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "summary": {
                    "type": "string",
                    "description": (
                        "A self-contained summary (at most 8000 "
                        "characters) of everything dropped by this "
                        "compaction that you may still need later: "
                        "file paths, decisions, test results, the "
                        "current state of the work, errors. It "
                        "replaces the dropped results in later "
                        "context, so anything missing from it is gone "
                        "for good."
                    ),
                },
            },
            "required": ["summary"],
        },
    },
}

#: The v2 loop's compact tool spec, derived from :data:`TOOL_SPEC` with
#: the description adapted to the loop context: the loop has no chat
#: store, so the tool collapses the iteration's in-memory tool results
#: (keep-recent) instead of hiding stored messages.
LOOP_COMPACT_TOOL_SPEC = {
    "type": "function",
    "function": {
        "name": LOOP_TOOL_NAME,
        "description": (
            "Compact this iteration's context: replace older tool "
            "results in the current message list with your summary "
            "while keeping the most recent ones verbatim. Later model "
            "calls in this iteration see the summary instead of the "
            "dropped results."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "summary": {
                    "type": "string",
                    "description": (
                        "A short summary (a few KB max) of what the "
                        "dropped tool results contained; it replaces "
                        "them in later context."
                    ),
                },
            },
            "required": ["summary"],
        },
    },
}

#: The shared summary validation: returns an ``error:`` string when the
#: summary is missing, not a string, empty, or over the cap, else
#: ``None``. Both the chat and the loop compact branches use it so the
#: cap and wording stay in one place.
def _validate_summary(arguments: dict) -> str | None:
    summary = arguments.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        return "error: compact requires a non-empty 'summary' string"
    if len(summary) > MAX_SUMMARY_CHARS:
        return (f"error: summary is {len(summary)} characters; the cap is "
                f"{MAX_SUMMARY_CHARS}. Write a shorter summary.")
    return None


def compact(chat_id: str | None, compact_fn, arguments: dict) -> str:
    """Compact all prior tool results in the current chat.

    ``chat_id`` is the id of the chat the turn belongs to; ``compact_fn``
    is the wired callable ``compact(summary) -> dict`` (the engine
    builds it from the turn's store: it collects every eligible
    tool-result id — all stored tool messages not already compacted —
    and records the compaction through the store API). Returns a small
    confirmation result, or an ``error:`` string.
    """
    if chat_id is None or compact_fn is None:
        return ("error: compact is not available in this context "
                "(no chat wired)")
    invalid = _validate_summary(arguments)
    if invalid is not None:
        return invalid
    summary = arguments["summary"]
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
    return f"compacted {len(ids)} tool result(s){saved_note}"

def loop_compact(loop_compact_fn, arguments: dict) -> str:
    """The v2 loop's compact branch: collapse in-memory tool results.

    ``loop_compact_fn`` is the wired callable ``compact(summary) ->
    dict`` built per iteration by the loop engine over the iteration's
    in-memory message list (keep-recent collapse via
    ``shared.context_pressure.collapse_tool_results``). The record it
    returns carries ``{"collapsed", "stripped_chars"}``. Returns a
    small confirmation result, or an ``error:`` string. The chat's
    store-backed path (:func:`compact`) is untouched by this branch.
    """
    if loop_compact_fn is None:
        return ("error: compact is not available in this context "
                "(no message list wired)")
    invalid = _validate_summary(arguments)
    if invalid is not None:
        return invalid
    summary = arguments["summary"]
    try:
        record = loop_compact_fn(summary)
    except Exception as exc:  # noqa: BLE001 - never escape a tool
        return f"error: {type(exc).__name__}: {exc}"
    record = record or {}
    collapsed = int(record.get("collapsed") or 0)
    stripped_chars = int(record.get("stripped_chars") or 0)
    saved = stripped_chars - len(summary)
    saved_note = (f" (~{saved} characters saved)" if saved > 0
                  else " (no net character savings)")
    return f"compacted {collapsed} tool result(s){saved_note}"

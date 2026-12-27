"""The `compact` tool: all-or-nothing compaction with a summary.

The model calls ``compact(summary="...")`` with no id selection: the
engine marks **all** prior tool results (every stored tool result not
already compacted — the old keep-recent guard was removed: a compact
may run at any point) for compaction. The tool never deletes or
modifies stored messages: it records the compaction through the store
API (``chats.ChatStore.record_compaction``). What the model sees
afterwards depends on the ``compactMode`` setting's view mode
(strip/placeholder/truncate — see ``ralphman/chat_engine/context.py``):
strip drops the recorded rows, placeholder keeps them in place as
pointers, truncate drops everything before the compact call. The
summary rides in this tool call's own arguments — never in the result
tool message, which is a mode-accurate confirmation line describing
what the mode actually dropped.

Why all-or-nothing: the model cannot see the tool_call_ids it would
need to select (they are API pairing metadata not surfaced back into
the model's context), so id selection is undrivable. Position-based
and content-based selection were considered and rejected as fragile.

The loop variant
------------------

The v2 loop (``ralphman/loop``) offers a loop-flavoured spec
:func:`loop_compact_spec_for` (the static :data:`LOOP_COMPACT_TOOL_SPEC`
is its module-level default): same ``summary`` parameter, a
description adapted to the loop context, and a wiring whose callable
operates on the iteration's in-memory message list (keep-recent
collapse via ``shared.context_pressure.collapse_tool_results``) instead
of the chat's store. The chat registry keeps :data:`TOOL_SPEC` and the
all-or-nothing semantics unchanged. The v1 loop registry
(``tools/loop_registry.py``) never sees either variant. Both spec
variants interpolate the effective summary cap (the
``compactSummaryMaxChars`` setting, :data:`MAX_SUMMARY_CHARS` default)
into the ``summary`` parameter description, so the description and the
enforcement can never disagree.

Validation (the tool must never half-apply):

* the summary is required, non-empty, and capped (the
  ``compactSummaryMaxChars`` setting; :data:`MAX_SUMMARY_CHARS` is the
  default); an unbounded summary defeats the purpose of compaction;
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
(:mod:`tools.chat_support.chat_registry`) only — the loop registries
(``tools/loop_registry.py``, ``tools/feature_board/loop_registry_v2.py``) must never
see it.
"""

from __future__ import annotations

TOOL_NAME = "compact"

#: The v2 loop's compact tool name (the in-memory variant). The chat's
#: store-backed tool keeps the plain ``compact`` name; the loop's
#: registration is v2-only.
LOOP_TOOL_NAME = "compact"

#: Default character cap on the summary. A few KB: the summary
#: replaces the stripped results, so it must stay small. The user can
#: raise or lower it via the ``compactSummaryMaxChars`` setting; the
#: caller resolves the effective cap and passes it in, and
#: :func:`_validate_summary` falls back to this constant when no cap
#: was supplied (the enforcement seam must never break on a missing or
#: invalid setting value).
MAX_SUMMARY_CHARS = 8000

#: Back-compat alias for the default cap (existing imports keep working).
COMPACT_SUMMARY_MAX_CHARS_DEFAULT = MAX_SUMMARY_CHARS


def resolve_summary_cap(max_chars: int | None = None) -> int:
    """The effective summary cap: ``max_chars`` when valid, else the default.

    The single resolution point for the cap: :func:`_validate_summary`
    enforces against this, and the spec builders interpolate the number
    into the ``summary`` parameter description, so the description and
    the enforcement can never disagree. ``None`` (or a non-int — a
    missing settings key or a hand-built settings dict in tests) keeps
    :data:`MAX_SUMMARY_CHARS`.
    """
    return max_chars if isinstance(max_chars, int) else MAX_SUMMARY_CHARS


def _validate_summary(arguments: dict, max_chars: int | None = None) -> str | None:
    """Validate the compact arguments; ``None`` when the summary is OK.

    ``max_chars`` is the effective cap resolved by the caller from the
    ``compactSummaryMaxChars`` setting; ``None`` falls back to
    :data:`MAX_SUMMARY_CHARS` (a missing settings key, or a hand-built
    settings dict in tests, must never break a turn).
    """
    summary = arguments.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        return "error: compact requires a non-empty 'summary' string"
    cap = resolve_summary_cap(max_chars)
    if len(summary) > cap:
        return (f"error: summary is {len(summary)} characters; the cap is "
                f"{cap}. Write a shorter summary.")
    return None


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
                        "A self-contained summary (a few KB max) of "
                        "everything dropped by this "
                        "compaction that you may still need later: "
                        "file paths, decisions, test results, the "
                        "current state of the work, errors. It "
                        "survives in this tool call's arguments — "
                        "the only copy later context keeps — so "
                        "anything missing from it is gone "
                        "for good."
                    ),
                },
            },
            "required": ["summary"],
        },
    },
}

#: The chat's compact tool description in PLACEHOLDER mode (the
#: ``compactMode`` setting selects it; see
#: :func:`TOOL_SPEC_DESCRIPTIONS`). It must describe EXACTLY the
#: placeholder view's real rules (``build_chat_messages``' placeholder
#: branch in ``ralphman/chat_engine/context.py``): every message keeps
#: its place, the stripped rows carry a pointer that does NOT embed the
#: summary, and the summary survives exactly once in this tool call's
#: own arguments (the result is a confirmation line, never the summary)
#: — so the model must not expect the summary to reach the stripped
#: rows, and compacting early is still safer.
TOOL_SPEC_PLACEHOLDER_DESCRIPTION = (
    "Compact the conversation context. Nothing is deleted from "
    "storage: the user still sees the full transcript in the UI. In "
    "every future model call, ALL prior tool results (all-or-nothing; "
    "there is no keep-recent) stay in place as pointer placeholders — "
    "the assistant messages that issued those calls keep their tool "
    "calls intact — and image parts of older user messages are "
    "stripped (only the newest message with images keeps its images). "
    "Your summary is NOT copied into the placeholder rows: it survives "
    "exactly once, in this tool call's own arguments, so "
    "make it self-contained — write into it anything you may still "
    "need later: file paths, decisions, test results, the current "
    "state of the work, errors — because the dropped results are "
    "otherwise gone from context. Compact early rather than late: the "
    "sooner you do it, the less context you lose."
)

#: The chat's compact tool description in TRUNCATE mode (the
#: ``compactMode`` setting selects it; see
#: :data:`TOOL_SPEC_DESCRIPTIONS`). It must describe EXACTLY the
#: truncate view's real rules (``build_chat_messages``' truncate
#: branch in ``ralphman/chat_engine/context.py``): everything before
#: the compact tool call is dropped from the model context — user
#: turns, assistant turns, images, and prior summaries — while the
#: call (with its summary arguments), its confirmation result, and
#: everything after them survive verbatim, and a new summary
#: supersedes any prior summaries the compact drops.
TOOL_SPEC_TRUNCATE_DESCRIPTION = (
    "Compact the conversation context. Nothing is deleted from "
    "storage: the user still sees the full transcript in the UI. In "
    "every future model call, EVERYTHING before this compact tool "
    "call is dropped from the context — user messages, assistant "
    "messages, images, and any prior summaries — while this call "
    "(with its summary arguments), its confirmation result, and "
    "everything after them survive. Your "
    "summary supersedes any prior summaries this compact drops, so "
    "it must be self-contained: write into it anything you may still "
    "need later — file paths, decisions, test results, the current "
    "state of the work, errors — because everything before the call "
    "is gone from context. Compact early rather than late: the "
    "sooner you do it, the less context you lose."
)

#: The summary parameter's description template: the ``summary``
#: description with the vague cap wording ("a few KB max") replaced by
#: the concrete number. The builders below
#: interpolate the EFFECTIVE cap into every chat spec variant, so the
#: model sees the number the tool function actually enforces (both go
#: through :func:`resolve_summary_cap`).
_SUMMARY_DESCRIPTION_TEMPLATE = (
    "A self-contained summary (at most {cap} characters) of "
    "everything dropped by this "
    "compaction that you may still need later: "
    "file paths, decisions, test results, the "
    "current state of the work, errors. It "
    "replaces the dropped results in later "
    "context, so anything missing from it is gone "
    "for good."
)


def _summary_parameter(max_chars: int | None) -> dict:
    """A fresh ``parameters`` block with the effective cap interpolated.

    Built per call (never a shared mutable dict) so the registry's
    module-level spec can never carry or mutate a resolved cap.
    """
    return {
        "type": "object",
        "properties": {
            "summary": {
                "type": "string",
                "description": _SUMMARY_DESCRIPTION_TEMPLATE.format(
                    cap=resolve_summary_cap(max_chars)),
            },
        },
        "required": ["summary"],
    }


#: The chat compact spec's descriptions, keyed by mode. Exactly ONE
#: description ships per settings selection: the engine's view builder
#: and the registry share this mapping so the description the model
#: sees always matches the rules the engine actually applies.
TOOL_SPEC_DESCRIPTIONS = {
    "strip": TOOL_SPEC["function"]["description"],
    "placeholder": TOOL_SPEC_PLACEHOLDER_DESCRIPTION,
    "truncate": TOOL_SPEC_TRUNCATE_DESCRIPTION,
}

#: The compact tool's mode-independent registry name (the module-level
#: constant lives above; aliased so this helper reads symmetrically).
_COMPACT_TOOL_NAME = TOOL_NAME


def compact_spec_for(mode: str, max_chars: int | None = None) -> dict:
    """The chat compact spec carrying ONLY ``mode``'s description.

    The tool NAME stays ``compact`` in every mode (one entry ships per
    settings selection); the description is selected from
    :data:`TOOL_SPEC_DESCRIPTIONS` so the model sees exactly the rules
    the engine's view builder applies. The ``summary`` parameter
    description carries the EFFECTIVE cap: ``max_chars`` is the cap the
    caller resolves from the ``compactSummaryMaxChars`` setting (the
    same value the tool function enforces), and ``None`` keeps
    :data:`MAX_SUMMARY_CHARS` so existing call sites keep working.
    The registry's spec dict is never mutated: the returned dict is a
    copy.
    """
    description = TOOL_SPEC_DESCRIPTIONS[mode]
    return {
        "type": TOOL_SPEC["type"],
        "function": {
            "name": _COMPACT_TOOL_NAME,
            "description": description,
            "parameters": _summary_parameter(max_chars),
        },
    }

#: The v2 loop's compact tool spec, derived from :data:`TOOL_SPEC` with
#: the description adapted to the loop context: the loop has no chat
#: store, so the tool collapses the iteration's in-memory tool results
#: (keep-recent) instead of hiding stored messages.
#: The description must match the loop engine's real collapse rules
#: exactly (see ``shared.context_pressure.collapse_tool_results``):
#: keep-recent collapse, and the dropped rows carry a plain pointer —
#: engine-driven collapses have no model-written summary to point at —
#: while a summary the model wrote still reaches later context once
#: through this tool call's own argument and confirmation result.
LOOP_COMPACT_TOOL_SPEC = {
    "type": "function",
    "function": {
        "name": LOOP_TOOL_NAME,
        "description": (
            "Compact this iteration's context: drop older tool "
            "results from the current message list while keeping the "
            "most recent ones verbatim. The dropped rows are replaced "
            "by a short placeholder — your summary is not copied into "
            "them; later model calls in this iteration see it through "
            "this tool call (its argument and result stay in "
            "context), exactly once. So write a self-contained "
            "summary: anything you may need later must be in it, "
            "because the dropped results are otherwise gone."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "summary": {
                    "type": "string",
                    "description": (
                        "A short summary (a few KB max) of what the "
                        "dropped tool results contained. It stays in "
                        "context via this tool call; it is not copied "
                        "into the dropped rows."
                    ),
                },
            },
            "required": ["summary"],
        },
    },
}

def compact(chat_id: str | None, compact_fn, arguments: dict,
            max_chars: int | None = None) -> str:
    """Compact all prior tool results in the current chat.

    ``chat_id`` is the id of the chat the turn belongs to; ``compact_fn``
    is the wired callable ``compact(summary) -> dict`` (the engine
    builds it from the turn's store: it collects every eligible
    tool-result id — all stored tool messages not already compacted —
    and records the compaction through the store API). ``max_chars`` is
    the effective summary cap from the ``compactSummaryMaxChars``
    setting (``None`` keeps the :data:`MAX_SUMMARY_CHARS` default).
    Returns a small confirmation result, or an ``error:`` string.
    """
    if chat_id is None or compact_fn is None:
        return ("error: compact is not available in this context "
                "(no chat wired)")
    invalid = _validate_summary(arguments, max_chars)
    if invalid is not None:
        return invalid
    summary = arguments["summary"]
    try:
        record = compact_fn(summary)
    except Exception as exc:  # noqa: BLE001 - never escape a tool
        return f"error: {type(exc).__name__}: {exc}"
    record = record or {}
    ids = [str(t) for t in (record.get("tool_call_ids") or [])]
    summary_chars = len(summary)
    # The engine's record carries the resolved mode (``compact_mode``):
    # strip and placeholder drop exactly the recorded tool results, so
    # one line covers both; truncate drops everything before this call
    # from the model context, so its line reports the mode-aware drop
    # set the engine computed instead of the recorded count.
    if record.get("compact_mode") == "truncate":
        dropped = int(record.get("dropped_messages") or 0)
        dropped_tools = int(record.get("dropped_tool_results") or 0)
        dropped_chars = int(record.get("dropped_chars") or 0)
        saved = dropped_chars - summary_chars
        saved_note = (f" (~{saved} characters saved)" if saved > 0
                      else " (no net character savings)")
        return (f"compacted: everything before this tool call was "
                f"dropped from context ({dropped} message(s), "
                f"{dropped_tools} tool result(s)){saved_note}")
    stripped_chars = int(record.get("stripped_chars") or 0)
    saved = stripped_chars - summary_chars
    saved_note = (f" (~{saved} characters saved)" if saved > 0
                  else " (no net character savings)")
    return f"compacted {len(ids)} tool result(s){saved_note}"

#: The loop variant's summary parameter description wording: the same
#: "stays in context via this tool call" contract as the static spec,
#: with the effective cap interpolated into the "a few KB max" slot.
_LOOP_SUMMARY_DESCRIPTION_TEMPLATE = (
    "A short summary (at most {cap} characters) of what the "
    "dropped tool results contained. It stays in "
    "context via this tool call; it is not copied "
    "into the dropped rows."
)


def loop_compact_spec_for(max_chars: int | None = None) -> dict:
    """The v2 loop's compact spec carrying the effective summary cap.

    Built per turn by the loop engine (``ralphman.loop.engine``) so the
    ``summary`` parameter description shows the number the tool
    function actually enforces: ``max_chars`` is the cap resolved from
    the loop ``Settings`` (``compact_summary_max_chars``), and ``None``
    keeps :data:`MAX_SUMMARY_CHARS`. The static
    :data:`LOOP_COMPACT_TOOL_SPEC` (the registry's module-level default)
    is never mutated: the returned dict is a fresh copy.
    """
    return {
        "type": LOOP_COMPACT_TOOL_SPEC["type"],
        "function": {
            "name": LOOP_COMPACT_TOOL_SPEC["function"]["name"],
            "description": (
                LOOP_COMPACT_TOOL_SPEC["function"]["description"]),
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {
                        "type": "string",
                        "description": (
                            _LOOP_SUMMARY_DESCRIPTION_TEMPLATE.format(
                                cap=resolve_summary_cap(max_chars))),
                    },
                },
                "required": ["summary"],
            },
        },
    }


def loop_compact(loop_compact_fn, arguments: dict,
                 max_chars: int | None = None) -> str:
    """The v2 loop's compact branch: collapse in-memory tool results.

    ``loop_compact_fn`` is the wired callable ``compact(summary) ->
    dict`` built per iteration by the loop engine over the iteration's
    in-memory message list (keep-recent collapse via
    ``shared.context_pressure.collapse_tool_results``). The record it
    returns carries ``{"collapsed", "stripped_chars"}``. ``max_chars``
    is the effective summary cap the loop engine resolves from its
    ``compact_summary_max_chars`` setting (``None`` keeps the
    :data:`MAX_SUMMARY_CHARS` default). Returns a small confirmation
    result, or an ``error:`` string. The chat's store-backed path
    (:func:`compact`) is untouched by this branch.
    """
    if loop_compact_fn is None:
        return ("error: compact is not available in this context "
                "(no message list wired)")
    invalid = _validate_summary(arguments, max_chars)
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

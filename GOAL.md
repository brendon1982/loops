# Goal C1: Rework the `compact` tool to all-or-nothing (no id selection)

First goal of the compact-rework series (C1–C2).

## The problem this solves

The `compact` tool (goal F2) requires the model to pass `tool_call_id`s
of the tool results to strip. But the model cannot see those ids —
they are API pairing metadata not surfaced back into the model's
context. The tool is therefore undrivable by the model as specified.

Position-based selection was considered and rejected (positions in the
model's view may not align with stored message order once the engine
injects watch placeholders, nudges, etc.). Content-based matching
(tool name + arguments) was also rejected as fragile.

## The new design (settled)

**All-or-nothing.** The model calls `compact(summary="...")` with no
id selection. The engine strips **all** tool results except the most
recent tool-result group (the keep-recent guard from F2 stays). The
summary is required and replaces everything stripped.

This is deliberately aggressive: tool results are the highest token
cost in a conversation (each capped at `maxOutput`, dozens per
session), and compaction only fires when context pressure is high
(F4's nudge). The model is already near the wall and needs to drop
things. The keep-recent guard ensures the current turn's in-flight
results survive.

## What to build

1. **`tools/compact.py`** — rework the tool:
   - Remove the `tool_call_ids` parameter. The only parameter is
     `summary` (string, required, capped at `MAX_SUMMARY_CHARS`).
   - Rewrite the tool description: "Compact the conversation: drop
     all prior tool results from future context and replace them with
     your summary. The most recent tool results are kept — you may
     still need them. Nothing is deleted from storage."
   - Simplify the validation: the only checks are (a) summary is
     present and within the cap, and ( (b) there is at least one
     compactable tool-result group (i.e. something older than the
     keep-recent guard). If nothing is compactable, return an error
     result saying so.
   - The success path: collect all eligible tool-result ids (every
     stored tool message whose group is not the most recent group),
     record the compaction via `record_compaction(chat_id, ids,
     summary)`, and return the confirmation with `stripped_chars`.

2. **`_make_compact_fn` in `ralphman/chat_engine.py`** — simplify:
   - Remove the unknown-id and already-compacted validation (no ids
     to validate).
   - Keep the keep-recent guard logic (most recent group survives).
   - Keep the `stripped_chars` estimate.
   - The function now takes `(summary)` instead of `(ids, summary)`.

3. **`tools/core.py` dispatch** — update the `compact` branch to call
   `compact(chat_id, compact_fn, arguments)` with the new signature
   (the arguments dict now only has `summary`).

4. **Tests** — update `tools/test_compact.py` (or wherever the compact
   tool tests live):
   - happy path: summary provided, eligible groups exist, compaction
     recorded with all eligible ids;
   - nothing compactable (only the most recent group exists): error
     result;
   - summary over the cap: error result;
   - summary missing: error result;
   - the tool spec has no `tool_call_ids` parameter.

## Constraints

- The tool remains chat-registry-only (`tools/chat_registry.py`).
- No changes to the store API (`record_compaction` / `list_compactions`)
  — the signature stays the same, just called with all eligible ids.
- No changes to F3's stripping logic beyond what naturally follows
  (it strips whatever ids are recorded; all-or-nothing just means more
  ids per record).
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- The model can call `compact(summary="...")` and it strips all prior
  tool results (except the most recent group), recording the
  compaction. No id selection required.
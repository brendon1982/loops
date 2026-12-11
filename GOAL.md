# Goal C2: Simplify F3 stripping for all-or-nothing compaction

Second goal of the compact-rework series (C1–C2). Depends on C1 (the
`compact` tool now records all eligible ids at once).

## Why this is a separate goal

C1 changes what gets *recorded* (all eligible ids in one compaction).
C2 changes what the *stripping logic* does with those records. They
touch different files (`tools/compact.py` + `chat_engine.py` vs
`chat_engine.py::build_chat_messages` + the UI marker) and can be
verified independently.

## The simplification

With all-or-nothing compaction, the group-atomicity surgery in
`build_chat_messages` (F3) gets simpler:

- **Before (F3):** strip a *subset* of tool results. This required
  editing assistant `tool_calls` arrays (remove stripped entries, keep
  survivors), handling the "all entries stripped + empty content →
  omit whole message" case, and the "partially stripped" case.
- **After (C2):** strip *all* tool results except the most recent
  group. The assistant messages that requested the stripped calls can
  be omitted entirely (their `tool_calls` arrays are now empty of
  compactable entries). The only surviving tool group is the most
  recent one, whose assistant message stays intact.

The "partially stripped assistant message" case disappears. The
"all entries stripped" case becomes the common case.

## What to build

1. **`build_chat_messages` in `ralphman/chat_engine.py`:**
   - Simplify the stripping logic: for each recorded compaction, omit
     all tool messages whose `tool_call_id` is in the compaction's id
     list, and omit the assistant messages whose `tool_calls` arrays
     become empty as a result (unless they have non-empty content).
   - The most recent tool-result group (not in any compaction) stays
     with its assistant message intact.
   - Multiple compactions still accumulate (each adds more stripped
     ids), but in practice all-or-nothing means one compaction covers
     everything eligible.

2. **Mid-turn refresh** (the F3 wiring in `run_chat_turn`): after a
   successful `compact` tool execution, rebuild the in-memory message
   list from the store + compactions. This logic stays the same — it
   already rebuilds after compaction. Verify it still works with the
   simplified stripping.

3. **UI marker** (`chat.js`): the "compacted" marker on tool bubbles
   stays as-is. With all-or-nothing, more bubbles get the marker at
   once, but the rendering logic doesn't change.

4. **Tests:**
   - builder: one compaction with all eligible ids → all those tool
     messages and their assistant messages are omitted; the most
     recent group survives;
   - builder: the surviving assistant message's `tool_calls` array is
     intact (no orphan entries);
   - builder: an assistant message with non-empty content but all
     tool_calls stripped → the message stays (content preserved);
   - turn: mid-turn compaction → next model call sees the stripped
     list;
   - the stored transcript is unchanged.

## Constraints

- No changes to the store API or the compaction record shape.
- The API message list must always be group-consistent (no orphan
  tool messages or orphan tool_calls entries).
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- `build_chat_messages` correctly strips all compacted tool results
  and their assistant messages, keeps the most recent group intact,
  and produces a group-consistent API message list.
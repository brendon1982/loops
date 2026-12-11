# Goal F2: the `compact` tool — progress

## Done

- **`tools/compact.py`** (new, `chat_rename` pattern): `TOOL_SPEC`
  (`tool_call_ids` array + `summary` string, both required),
  `MAX_SUMMARY_CHARS = 4000`, and the pure `compact(chat_id, compact_fn,
  arguments)` function. It validates argument shape (non-empty id list,
  no blanks/duplicates, non-empty summary, cap enforced), calls the
  wired `compact_fn(ids, summary)`, and returns a small confirmation
  (ids, echoed summary, character-savings estimate from the record's
  `stripped_chars`). Exceptions from the callable become `error:`
  results; missing wiring reports "not available".
- **`tools/core.py`**: `compact` dispatch branch (new `compact_fn=None`
  kwarg on `execute_tool`, mirroring `chat_rename_fn`) plus metadata
  labelling (`compact A, B`).
- **`tools/chat_registry.py`**: `COMPACT_SPEC` appended to `TOOLS`
  (chat-only).
- **`ralphman/chat_engine.py`**: `_make_compact_fn(store, chat_id)`
  builds the per-turn callable. It validates against stored messages
  and records via F1's `record_compaction` — never deletes/modifies
  messages. Refusals (all raise `ValueError`, nothing recorded):
  unknown ids (lists valid ids), already-compacted ids (lists what is
  still available, via F1's `stripped_tool_call_ids`), and the most
  recent tool-result group (keep-recent guard; a group is a maximal run
  of tool messages sharing one `tool_call_id`). Success returns the
  stored record plus `stripped_chars`. The turn loop passes
  `compact_fn` in `tool_kwargs` alongside `chat_id`/`chat_rename_fn`.
- **`tools/test_compact.py`** (new, 22 tests): happy path, every
  validation failure with no side effects, summary cap, dispatch
  through the chat registry, metadata label, registry isolation
  (present in chat registry, absent from v1/v2 loop registries).
- **`ralphman/tests/test_chat_engine.py`**: two engine-level tests —
  a two-turn scenario where the model runs a fresh tool call (so the
  keep-recent guard doesn't trip) then compacts the earlier results:
  the compaction is recorded via F1's API, the tool result carries the
  summary, the assistant message with the compact call stays intact,
  and stored messages are never modified. Plus an unknown-id refusal
  test (nothing recorded, valid ids listed in the error). Registry
  count assertion updated 29 → 30 with `compact` in the name list.
- **`tools/test_tools.py`**: the two exact-name-list assertions
  (`test_all_tools_registered`,
  `test_chat_registry_exposes_core_and_board_tools`) updated to
  include `compact`.

## Verification

- `python run_tests.py` → 16/16 test files PASS (js: PASS), full
  suite green.

## Status

Goal F2 complete. Definition of done met: the model can call `compact`
with valid ids and a summary; the compaction is recorded; every invalid
selection is refused with actionable feedback and no side effects.
# Progress

## Goal 3: chat_rename tool — DONE (implemented and verified)

### What was built this iteration

1. **`tools/chat_rename.py`** (new): `TOOL_SPEC` (name `chat_rename`,
   required string param `title`) plus a pure `chat_rename(chat_id,
   rename, arguments)` function. Reports `error: ... not available in
   this context (no chat wired)` when the wiring is missing, rejects an
   empty title, never lets exceptions escape, and returns
   `chat renamed to "<title>"` on success.
2. **`tools/core.py`**: added `CHAT_RENAME_SPEC` import/constant, a
   `chat_rename` dispatch branch in `make_execute_tool` (new kwargs
   `chat_id: str | None = None` and `chat_rename_fn=None`, both
   defaulting to `None`), and a `tool_metadata` label branch producing
   `chat_rename "<title>"`.
3. **`tools/chat_registry.py`**: appended `CHAT_RENAME_SPEC` to `TOOLS`
   (chat registry only; loop registries untouched).
4. **`ralphman/chat_engine.py`**: added `_make_chat_rename_fn(store,
   chat_id)` — builds the rename callable, preferring goal 1's shared
   helper `chat_api.rename_chat` (store rename + `chat_updated` SSE
   event) when the global store matches the turn's store, with a
   direct store-rename + bus-publish fallback otherwise. `run_chat_turn`
   now passes `chat_id` and `chat_rename_fn` into every `execute_tool`
   call.
5. **Tests**:
   - `tools/test_chat_rename.py` (new, 13 tests): tool function
     behavior, wired dispatch through `chat_api.rename_chat` (verifies
     store rename + `chat_updated` event), unwired error, metadata
     label, chat-registry presence, v1/v2 loop registry absence and
     unknown-tool rejection, spec shape.
   - `ralphman/tests/test_chat_engine.py`: new engine-level test that a
     `chat_rename` tool call during a turn renames the chat; updated the
     registry-count test (26 -> 27) and tool-name list.
   - `tools/test_tools.py`: updated both expected chat-registry tool
     name lists to include `chat_rename`.

### Verification

- `python -m unittest tools.test_chat_rename` — 13 tests OK.
- `python -m unittest ralphman.tests.test_chat_engine` — 25 tests OK.
- Full suite `python run_tests.py` — 11/11 test files passed, 43 JS
  tests passed, no failed modules.

### Acceptance criteria status

- [x] Renaming via the tool goes through goal 1's shared helper
      (store rename + `chat_updated` event) — tested end to end.
- [x] Chat-only; absence in both loop registries tested.
- [x] All existing tests pass.

### Next step

None — goal 3 is complete and committed (`39a6498`).
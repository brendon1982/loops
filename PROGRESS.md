# Progress: split chats.py and chat_engine.py — COMPLETE

## Final state

- `ralphman/chats` package (was `chats.py`, 871 lines):
  - `base.py` (134): constants, `chat_db_path`, error types, row
    converters, migration/sqlite helpers.
  - `messages.py` (282): `MessageOperations` mixin.
  - `compactions.py` (74): `CompactionOperations` mixin.
  - `store.py` (475): `ChatStore(MessageOperations, CompactionOperations)`
    — catalogue ops + `__init__` + `close`/`_flush_now`/`close_chat`.
  - `__init__.py` (41): re-exports the public surface.
- `ralphman/chat_engine` package (was `chat_engine.py`, 858 lines):
  - `context.py` (338): constants + `chat_system_prompt` +
    `api_key_from_env` + `stripped_tool_call_ids` +
    `build_chat_messages` + `TurnCancelled` + watch block +
    `resolve_chat_context` (the missing final `return 'Current chat: ...'`
    line was restored this iteration — that was the root cause of the 4
    failing tests).
  - `tools_fn.py` (187): `_make_chat_rename_fn`, `_make_compact_fn`, and
    tail helpers.
  - `turn.py` (388): `run_chat_turn`.
  - `__init__.py` (74): re-exports everything.

## Verification

- All modules ≤ 475 lines (well under the 500-line cap).
- Chat-related tests: 149 tests OK (`test_chats`,
  `test_chat_engine_builder/turn/compaction/tools/duplicates/system`,
  `test_chat_endpoints`, `test_chat_classifier`).
- Full suite: 798 tests, 1 failure —
  `test_coordinator_recovery.PipelineEventPublishTest.test_sink_events_publish_on_feature_and_board_channels`.
  Confirmed **pre-existing and unrelated**: the same failure occurs on
  the untouched HEAD tree (verified via `git stash -u` + full run), and
  the test passes in isolation (timing-sensitive). No chats/chat_engine
  references in that test file.
- No import-site changes needed: all consumers use
  `import chats` / `from chats import ...` / `import chat_engine`, which
  resolve to the new packages via the re-exporting `__init__.py`.
- Pure refactor: no behavior or API changes.
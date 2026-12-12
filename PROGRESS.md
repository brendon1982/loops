# Progress

## Goal: Split ralphman/tests/test_chats.py — COMPLETE

Split the 877-line `ralphman/tests/test_chats.py` into per-area modules
mirroring the `ralphman/chats/` package layout, following the
`test_chat_engine_*.py` + `chat_engine_helpers.py` conventions.

### New files

- `ralphman/tests/chats_helpers.py` — shared fixtures/helpers: sys.path
  setup, migrations import, `ChatTemplateMixin`, `ChatStore`,
  `ChatNotFoundError`, `chat_db_path`, `inspect_connect`,
  `journal_mode_of`, `get_schema`, `OLD_CATALOGUE_DDL`,
  `OLD_MESSAGES_DDL`, `_table_ddl`, `remove_db_files` (the duplicated
  `_remove_db_files` helpers became this one shared function).
- `ralphman/tests/test_chats_store.py` (447 lines) — catalogue CRUD,
  positions/ordering, per-chat databases, connection lifecycle,
  migrations (28 tests).
- `ralphman/tests/test_chats_messages.py` (123 lines) — message
  round-trips, ordering, tool calls, usage, clear (12 tests).
- `ralphman/tests/test_chats_compactions.py` (165 lines) — compaction
  migration + record/list round-trips (8 tests).
- `ralphman/tests/test_chats_base.py` (180 lines) — timer-flush and
  journal-mode seam tests (5 tests).

### Changes

- Deleted `ralphman/tests/test_chats.py`.
- Removed `ralphman/tests/test_chats.py` from the ALLOWLIST in
  `tests/test_file_size_guardrail.py`.

### Verification

- Before: `python -m unittest tests.test_chats` → 57 tests, OK.
- After: the four new modules → 57 tests, OK (same count, names
  unchanged; only the class holding message tests was renamed
  `ChatStoreTest` → `ChatMessagesTest` since the class was split).
- Full suite: `python run_tests.py` → VERDICT: PASS (1556 tests, 0
  failures).
# Progress

## Goal
Fix `ResourceWarning: unclosed database` warnings when running the chat engine tests.

## Investigation
- Root cause 1: `ChatStore` caches per-chat sqlite connections in
  `_chat_connections` and only closes them on `delete_chat`. Tests create
  chats and never delete them, so connections stay open until GC.
- Root cause 2: catalogue access used `with self._connect_catalogue() as conn:`
  — but `with conn:` on a sqlite3 connection only commits/rolls back a
  transaction; it does NOT close the connection. Every catalogue operation
  leaked an open connection.

## Fix (ralphman/chats.py)
- Added `_catalogue()` context manager that yields a catalogue connection,
  commits on success, rolls back on error, and always closes it. Replaced all
  `with self._connect_catalogue()` usages with it.
- Added `ChatStore.close()` to close all cached per-chat connections.
- Tests (`test_chat_engine.py`, `test_chats.py`, `test_chat_endpoints.py`)
  now call `store.close()` in `tearDown`.

## Verification
- `python -m unittest tests.test_chat_engine` — 13 tests OK, no warnings.
- Full python suite `python -m unittest discover -s tests -p "test_*.py"` —
  104 tests OK, no warnings.

Status: COMPLETE.

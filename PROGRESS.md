# Progress

## This iteration

Fixed the cross-thread connection close in `ralphman/chats.py`:

- `_connect_chat` now opens cached connections with
  `sqlite3.connect(path, check_same_thread=False)` and reuses the single
  cached connection regardless of the calling thread. This lets the HTTP
  server thread close a connection opened by the main thread during
  `delete_chat` (previously `conn.close()` raised `sqlite3.ProgrammingError`
  cross-thread, leaving the file locked and DELETE returning 500).
- Removed the now-obsolete `_chat_connection_threads` registry.
- `_remove_file` retry loop (added last iteration) kept as a safety net for
  the brief handle-release delay on Windows.
- Updated `test_chats.py`: replaced `test_connection_not_shared_across_threads`
  with `test_connection_usable_across_threads`, which verifies the cached
  connection works from another thread and can be closed from a different
  thread without raising.
- Deleted the leftover repro script `ralphman/tests/_repro_delete.py`.

## Current state

All acceptance criteria met and verified:

- Selected chat message only shows when no chat is selected; chat component
  only shows when a chat is selected (chat.js + chat.test.js).
- Deleting a chat releases open SQLite connections before removing the file
  (test_delete_chat_with_open_connection_removes_file passes).
- In-app delete confirmation dialogue (confirm.js + confirm.test.js), no
  browser alert/confirm.
- Features unit tested.

Test results:
- `ralphman`: `python -m unittest discover -s tests` → 95/95 OK
- `ralphman`: `node tests/run-all.js` → 9/9 test files passed
- root: `python -m unittest discover -s tests -t .` → 22/22 OK

## Next step

None — goal complete. Committing.
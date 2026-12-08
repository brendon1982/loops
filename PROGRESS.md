# Progress

## Goal
Enhance Ralph Man: deleting a chat first closes any open connections to that
chat so the file is no longer locked.

## Done
- `ralphman/chats.py`:
  - `ChatStore` now caches per-chat SQLite connections (`_chat_connections`,
    keyed by chat id, with the owning thread tracked in
    `_chat_connection_threads`).
  - `delete_chat` closes any open connection to the chat's database
    (`_close_chat_connections`) before removing the file, so the file is no
    longer locked (matters on Windows).
  - Added public `close_chat(chat_id)` to release a chat's connection on
    demand.
  - `_connect_chat` reuses the cached connection only from the thread that
    opened it (SQLite connections are thread-bound); other threads get a
    fresh connection.
- `ralphman/tests/test_chats.py`: added unit tests:
  - delete closes the open connection (connection becomes unusable),
  - delete removes the file even with an open connection,
  - delete does not close other chats' connections,
  - `close_chat` releases the connection without deleting the chat,
  - `close_chat` on unknown chat is a no-op,
  - `_connect_chat` reuses the cached connection,
  - connections are not shared across threads,
  - a fresh connection is opened after close.

## Verification
- `python -m unittest discover -s tests` in ralphman: 94 tests, OK.
- Root suites: tests/ (22), tools/ (27+55), test_ralph_feeder: all OK.
- JS tests (ralphman/tests/run-all.js): 8/8 files passed.
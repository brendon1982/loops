# Goal

Close all SQLite connections cleanly when the RalphMan web server shuts
down: call `ChatStore.close()` during server shutdown, and close the
previous store when `configure()` replaces it.

## Background (already investigated — do not re-investigate)

`ralphman/chats.py` uses two kinds of SQLite connections:

* The **catalogue DB** (`data/chats.db`) is accessed via the
  `_catalogue_conn()` context manager, which always closes the
  connection in a `finally` block. These are fine — no changes needed.
* The **per-chat DBs** (`data/chats/chat-<id>.db`) are cached in
  `ChatStore._chat_connections` (opened with `check_same_thread=False`)
  and are only closed by `delete_chat()` or explicit
  `close()` / `close_chat()` calls.

`ChatStore.close()` exists and closes every cached per-chat connection,
but nothing in the server ever calls it:

* `ralphman/server.py` `main()` calls `shutdown_all()` in a `finally`
  block on shutdown, but `shutdown_all()` only stops the feeder and loop
  subprocesses — it never touches `chat_store`.
* `configure()` in `server.py` replaces the module-level `chat_store`
  with a new `ChatStore` without closing the old one, leaking its cached
  connections (relevant for tests and multi-instance use).

Consequence: at interpreter shutdown the cached connections are only
finalized by garbage collection, producing
`ResourceWarning: unclosed database` noise (verified), and on Windows
file handles linger until process teardown.

## Required changes

1. **`ralphman/server.py`**
   - In `shutdown_all()` (or in `main()`'s `finally` block alongside it),
     call `chat_store.close()` so every cached per-chat connection is
     closed on shutdown. Keep the existing feeder/loop shutdown behaviour.
   - In `configure()`, close the existing module-level `chat_store`
     (if any) before replacing it with the new `ChatStore`.
2. **`ralphman/tests/`**
   - Add a test that `shutdown_all()` (or the shutdown path) closes the
     store's cached connections — e.g. create a chat, add a message, run
     the shutdown path, and assert the cached connection is closed /
     `_chat_connections` is empty.
   - Add a test that calling `configure()` twice closes the first
     store's connections.

## Acceptance criteria

- Running the server, creating a chat, and stopping it with Ctrl-C
  produces no `ResourceWarning: unclosed database` output.
- `configure()` called twice leaves the first store's cached connections
  closed.
- Existing tests still pass: `cd ralphman && python -m pytest tests/ -q`
  (or the project's usual test command) is green, including the new
  tests.
- No behaviour change for the catalogue DB or for `delete_chat()`.

# Goal: Time-based flush for buffered chat-store writes — COMPLETE

## Status: Done (iteration 2)

The previous iteration's implementation deadlocked/hung the concurrency
test. Root causes found and fixed this iteration:

1. **Lock-order deadlock**: `_touch` held `_catalogue_write_lock` while
   `_maybe_commit` took `_write_lock`, while the timer took
   `_write_lock -> _catalogue_write_lock` — classic AB-BA deadlock.
   Fixed by enforcing a strict lock order: `_write_lock ->
   _catalogue_write_lock -> _chat_lock -> _chat_conn_lock`. `_touch`
   now releases the catalogue lock before `_maybe_commit`, and
   `_flush_commits` takes `_catalogue_write_lock` itself.

2. **Name collision**: `_chat_busy` dict shadowed the `_chat_busy()`
   method (`TypeError: 'dict' object is not callable`). Renamed the
   method to `_chat_busy_count`.

3. **Race on `_chat_connections` dict**: `_connect_chat` could create a
   second connection for the same chat while the timer iterated the
   dict. Fixed with per-chat-lock creation + `_chat_conn_lock` guarding
   the dict.

4. **Shared catalogue connection used concurrently**: reads
   (`get_chat`, `list_chats`, ...) ran on the shared catalogue
   connection with no lock, so the timer's commit hit "bad parameter or
   other API misuse". Fixed with `_catalogue_lock` held around every
   catalogue statement (the `_catalogue_conn` context manager, `_touch`,
   and the flush commit).

## Implementation summary

- `ChatStore` starts a daemon timer thread (`_flush_timer`) that flushes
  buffered writes when `_pending_writes > 0`, at most `_FLUSH_INTERVAL`
  (1.0s) after the first pending write. `flush_interval` ctor param is a
  test seam.
- `close()` stops the timer, then flushes via `_flush_now()`;
  `delete_chat()`/`create_chat()`/`rename_chat()` use `_flush_now()` too.
- Per-message commit in `add_message` unchanged; `_COMMIT_EVERY`
  count-based path unchanged (additive time bound).
- Locks: `_write_lock` (pending counter + flush), `_catalogue_lock`
  (all catalogue-connection statements), `_catalogue_write_lock`
  (kept for compat, now redundant but harmless), per-chat locks,
  `_chat_conn_lock` (connections dict), `_chat_busy` counters.

## Tests

- `tests/test_chats.py::TimeBasedFlushTest`:
  - `test_buffered_writes_flush_within_time_bound` — flush below count
    bound within interval (verified via separate raw connection).
  - `test_close_flushes_pending_writes` — close() flushes with huge
    interval.
  - `test_concurrent_add_message_with_timer_flush` — 4 threads x 20
    writes + 0.01s timer; stable across 8 consecutive runs.
- Full suite: `python run_tests.py` — 11/11 test files passed, 0 failed
  (verified twice).
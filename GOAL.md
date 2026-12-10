# Goal: Time-based flush for buffered chat-store writes

Bound the unflushed-write window in `ChatStore` with a time component,
so buffered catalogue writes never sit in memory indefinitely.

## Context — the problem

`ralphman/chats.py::ChatStore` batches catalogue writes:
`_maybe_commit()` flushes only after `_COMMIT_EVERY = 10` writes, with
no time component. Between flushes the cached connections sit in an
open transaction. The buffered data is only the catalogue `updated`
timestamp (message content is committed per `add_message`), so the
impact is cosmetic — but it is exactly the "stuff sitting in memory"
that should be bounded, and a hard kill leaves the catalogue
transaction open.

## What to build

1. **Time-based flush**: add a bounded flush trigger so that when
   `_pending_writes > 0`, buffered writes are committed after at most
   ~1–2 seconds. Options, pick the simplest that fits the codebase:
   - a small daemon timer thread started with the store (stopped in
     `close()`), or
   - a timestamp check inside `_maybe_commit()` / `_touch()` (flush if
     the oldest pending write is older than the interval) combined
     with a flush on read paths that could otherwise wait forever.

   The timer-thread approach is preferred if it stays simple; the
   timestamp approach is acceptable if the timer feels heavy.

2. **Flush on close stays**: `close()` and `delete_chat()` must keep
   calling `_flush_commits()` (they already do).

3. **Thread safety**: the store's connections are shared across
   threads (`check_same_thread=False`); the flush path must not
   introduce races with `add_message` / `_touch` (a lock around the
   pending-write counter and flush is fine).

## Constraints

- Do not change the per-message commit in `add_message` (that
  durability contract stays).
- Do not change `_COMMIT_EVERY` semantics for the count-based path;
  the time-based flush is additive.
- Stdlib only (`threading`, `time`).

## Tests

- A test that buffered writes are flushed within the time bound even
  when fewer than `_COMMIT_EVERY` writes have occurred (use a short
  interval in the test).
- A test that `close()` still flushes everything.
- A concurrency smoke test: parallel `add_message` calls plus the
  timer flush produce no exceptions and a consistent catalogue.
- The existing test suite must still pass (`run_tests.py`).

## Acceptance criteria

- [ ] Buffered catalogue writes are committed within ~1–2 seconds of
      the first pending write, regardless of write count.
- [ ] No new races; `close()`/`delete_chat()` behaviour unchanged.
- [ ] Tests pass; the full suite passes.
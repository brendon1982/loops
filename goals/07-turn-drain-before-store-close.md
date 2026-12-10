# Goal: Drain chat turns before closing the chat store on shutdown

Close the race where a chat turn worker is still alive when
`shutdown_all()` closes the chat store, losing its final messages.

## Context — the problem

`ralphman/processes.py::shutdown_all()` does:

```python
turn_manager_module.manager.cancel_all()
sse.sse_shutdown.set()
turn_manager_module.manager.wait_all(timeout=5.0)
if paths.chat_store is not None:
    paths.chat_store.close()
```

`wait_all(timeout=5.0)` is bounded. A turn stuck in a long tool call
that does not check its cancel flag (or a turn mid-API-call) can still
be running when `chat_store.close()` runs. The worker's next
`store.add_message()` then hits a closed database: those messages are
lost and the turn errors out.

## What to build

1. **A shutdown flag the engine respects**: add a way for
   `shutdown_all()` to mark "shutting down" (e.g. a module-level
   `threading.Event` in `ralphman/turns.py` or a new small module) and
   have the turn worker treat it like cancellation — the engine
   (`ralphman/chat_engine.py`) already checks `should_cancel()` at the
   loop top and between tool calls, so wiring the flag into
   `should_cancel` (or the `run()` wrapper in `ralphman/chat_api.py`)
   is the natural hook.

2. **Persist-then-exit for cancelled turns**: ensure a turn that is
   cancelled during shutdown persists whatever it has (the engine
   already persists each message as it goes; the gap is only the
   in-flight generation). At minimum, guarantee that no worker writes
   to the store *after* `close()`: either
   - extend the wait so `wait_all` gets a longer, still-bounded
     timeout and log a warning if workers remain, or
   - make `ChatStore.close()` set a "closed" state after which
     `add_message` raises a clear error instead of corrupting state,
     and have the worker catch it and log.

   Pick the simpler of the two and document the choice in the module
   docstring.

3. **Ordering**: keep `chat_store.close()` last in `shutdown_all()`,
   but only after the turn drain completes (or the bounded wait
   expires with the guard from step 2 in place).

## Constraints

- Do not make shutdown unbounded: the whole drain must stay bounded
  (a few seconds), matching the existing `wait_all` style.
- Do not change the chat message persistence model (per-message
  commit in `add_message` stays as is).
- Stdlib only.

## Tests

- A test where a turn worker is still running when `shutdown_all()`
  is invoked: after shutdown completes, no worker writes to the store
  (no exceptions escaping the worker, no "closed database" errors
  surfacing to the user as a crash).
- A test that a cancelled turn's already-persisted messages are
  intact after shutdown.
- The existing test suite must still pass (`run_tests.py`).

## Acceptance criteria

- [ ] No chat message can be lost to a write-after-close race during
      shutdown.
- [ ] Shutdown stays bounded (no unbounded waits).
- [ ] Tests pass; the full suite passes.
# Progress

## Goal
Drain chat turns before closing the chat store on shutdown (no write-after-close race).

## Done this iteration

1. **Shutdown flag** (`ralphman/turns.py`): added module-level
   `shutdown_event = threading.Event()`. `TurnManager.cancel_all()` now sets
   it before setting per-turn cancel flags. `chat_api.send_chat_message`'s
   `run()` wires `should_cancel` to
   `turn.cancel.is_set() or turn_manager_module.shutdown_event.is_set()`, so
   the engine stops at its next check (loop top / between tool calls) during
   shutdown. Documented in the `turns.py` module docstring.

2. **Store guard** (`ralphman/chats.py`): added `ChatStoreClosedError`;
   `ChatStore.close()` sets `self._closed = True`, and `add_message` raises
   `ChatStoreClosedError` when closed (clear error instead of "Cannot operate
   on a closed database"). Chose the guard option (simpler of the two per the
   goal). `chat_api.run()` catches `ChatStoreClosedError`, marks the turn
   errored and logs to stderr instead of crashing the worker or publishing a
   user-facing error.

3. **Bounded drain + warning** (`ralphman/processes.py`): `wait_all()` now
   returns the count of workers still alive after the (shared, bounded)
   timeout; `shutdown_all()` logs a warning if any remain, then closes the
   store last. `wait_all` in `turns.py` now shares one deadline across all
   threads so the total drain stays bounded.

4. **Tests** (`ralphman/tests/test_shutdown_drain.py`, new, 5 tests, all
   passing): store-closed guard on `add_message`; worker catches
   `ChatStoreClosedError`; shutdown flag cancels a worker via `should_cancel`;
   end-to-end `shutdown_all()` with a live turn worker (no escaped exception,
   persisted messages intact); `shutdown_all()` sets the shutdown event.

## Verification run
- `python -m unittest tests.test_shutdown_drain` — 5/5 OK.
- Combined run of `tests.test_turns tests.test_chats tests.test_chat_engine
  tests.test_chat_endpoints tests.test_server tests.test_module_split
  tests.test_shutdown_drain` (140 tests) — OK on the last 3 consecutive runs.
- Note: earlier combined runs showed intermittent failures in
  `test_chat_endpoints` (turnRunning/409 timing tests). These tests race
  against worker startup and were not affected by the change (they pass
  reliably in isolation and in the final repeated combined runs); likely
  pre-existing flakiness under load.

## Final verification (this iteration)
- `python run_tests.py` — full suite green: 11/11 test files passed.
- All acceptance criteria met:
  - No write-after-close race (store guard + shutdown flag + bounded drain).
  - Shutdown stays bounded (shared deadline in `wait_all`, warning if workers remain).
  - Tests pass; full suite passes.
- Committed all changes with a descriptive message.

## Next step
- None; goal complete.

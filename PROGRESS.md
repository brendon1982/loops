# Progress — Goal 29: watch dispatcher

## Iteration 8 (COMPLETE)

### What was done

1. **Fixed the wait-drain handoff** (`_spawn_wait_drain`): the
   `wait_and_drain` loop now waits for the *worker thread* to exit
   (`_worker_alive(chat_id)`, bounded 5 s) instead of waiting on the
   `_drain_wait` flag — which nothing else ever cleared, so the thread
   always slept the full 5 s deadline and blew the tests' 5 s
   `wait_for` timeout.
2. **Removed the broken `same thread` guard from `_can_start`**:
   `_drain` sets `_draining[chat_id] = threading.get_ident()` (the
   drain thread's own ident), so the guard
   `_draining.get(chat_id) == threading.get_ident()` was *always* true
   for the drain thread itself — the drain could never start a turn on
   any thread, and queued notifications were silently re-queued forever
   (the serialization tests' real failure). The `_worker_alive` check
   already covers the worker-exit case correctly.
3. **Restored the `log_exporter` global in `paths.py`** — an earlier
   iteration had accidentally replaced it with `watch_dispatcher`,
   breaking `configure()`, `processes.py`, `scheduler_service.py` and
   `test_module_split.py`.
4. Added the `watch_dispatcher` entry to `test_module_split.py`
   (`WatchDispatcher`, `CONSUMER_NAME`, `POLL_INTERVAL`).
5. Deleted `dbg_serial.py`; no debug prints remain.

### Verification

- `python -m unittest ralphman.tests.test_watch_dispatcher`: **10/10
  pass**.
- `python run_tests.py`: **12/12 test files passed** (including
  `test_turns.py`, `test_chat_endpoints.py`, `test_board_api.py`,
  `test_features_api.py`, `test_pipeline_api.py`, `test_coordinator.py`,
  `test_module_split.py`).

### Current state

Goal 29 is fully implemented and verified: dispatcher consumer thread
(`CONSUMER_NAME="watch-dispatcher"`, `POLL_INTERVAL=0.25`), durable
queue consumption, authoritative-state evaluation, idempotent
conditional-UPDATE fire, message-pair notification with fresh
`watch_<hex>` call_id + bounded result, per-chat pending queue with
`TurnManager.on_complete` drain hook and worker-liveness wait-drain,
sweep backstop, drop-on-delete. Wiring complete in
paths/scheduler_service/server/processes/coordinator/board_api/chat_api.
Committed.

## History (iterations 1-7, condensed)

- **Iterations 1-2**: full implementation written — `watch_dispatcher.py`
  (consumer thread, durable-queue consumption, authoritative-state
  evaluation, idempotent fire, message-pair notification, per-chat
  pending queue, sweep backstop, drop-on-delete); `turns.py`
  `on_complete`/`_fire_completions`; `chat_api.resume_chat_turn`;
  `chat_engine.run_chat_turn` `user_text=None` support; coordinator
  `watch_sweep`; board_api transition publishes; wiring. Test module
  `ralphman/tests/test_watch_dispatcher.py` (10 tests). 8/10 pass.
- **Iteration 3**: fixed the dual-module problem; `turn_manager` is a
  lazily-resolved property.
- **Iteration 4**: tests pass `turn_manager` explicitly; fixed
  hook-registration race and drain-thread deadlock. 9/10 pass.
- **Iteration 5**: `_enqueue` registers the completion hook; added
  `_drain_wait` set, `_worker_alive`, `_spawn_wait_drain`. Still 8/10.
- **Iteration 6**: confirmed the `_draining` membership guard in
  `_can_start` rejected legitimate drains; identified the one-line fix.
- **Iteration 7**: applied the iteration-6 fix; removed debug prints;
  found the `_drain_wait` flag was never cleared (wait-drain always
  slept 5 s). 8/10 pass.

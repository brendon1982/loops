# Goal: Speed up the HTTP-server and scheduler test modules in ralphman/tests

After the board-test SQLite work and the parallel runner, the next
largest items in the `ralphman` suite are the modules that spin up real
HTTP servers, scheduler threads, and poll loops per test. Profile them
and remove the avoidable overhead.

## Context — the problem

Per-module timings (see `investigations/time_ralphman_modules.py`):

```
test_board_api       6.3s  (37 tests)
test_coordinator     5.2s  (20 tests)  <- new module, not yet profiled
test_features_api    4.5s  (33 tests)  <- new module, not yet profiled
test_scheduler       4.4s  (19 tests)
test_pipeline_api    2.6s  (17 tests)  <- new module, not yet profiled
test_chat_endpoints  2.3s  (18 tests)
```

Known patterns from reading the code:

- `test_board_api.py` and `test_chat_endpoints.py` bind a real
  `ThreadingHTTPServer` in `setUp` and shut it down in `tearDown` —
  55 server lifecycles, each with socket bind/listen, a `serve_forever`
  thread, blocking `shutdown()`, and thread join. `test_server.py`'s
  `StaticCacheControlTest` already demonstrates the better pattern:
  one server per class via `setUpClass`/`tearDownClass`.
- `test_scheduler.py` starts a real `Scheduler` thread per test with
  `wait_for()` poll loops (`sleep(0.01)`, 5s deadlines) and three
  hard-coded `time.sleep(0.15)` blocks.
- `test_board_sse.py`, `test_sse.py`, `test_turns.py`, and
  `test_log_exporter.py` use the same spawn-thread-then-poll pattern.
- The four newer modules (`test_coordinator`, `test_features_api`,
  `test_pipeline_api`, `test_coordinator_api`) have not been profiled
  at all; they may share the same patterns or have their own.

## What to build

1. **Profile first**: run each of the six modules above under
   `cProfile` (pattern: `investigations/profile_board.py`) and record
   the top costs in PROGRESS.md before changing anything.
2. **Class-level HTTP servers**: convert `test_board_api.py` and
   `test_chat_endpoints.py` to `setUpClass`/`tearDownClass` servers
   where tests allow it. Tests that need a *fresh* server (e.g. after
   mutating global `paths` state) may keep per-test servers — judge per
   test, not per file. Isolation of board/chat *data* between tests
   must be preserved (each test still gets its own store/temp state).
3. **Scheduler/SSE poll loops**: where the production code already
   supports injection (e.g. `poll_interval` parameters, injectable
   sleep/clock as in `tools/board_watch.py`), use it to shrink the
   fixed sleeps. Replace hard-coded `time.sleep(0.15)` "let a few poll
   cycles pass" blocks with condition-based waits on the smallest
   sane interval. Do not change production defaults.
4. **New modules**: apply whatever the profile shows for
   `test_coordinator`, `test_features_api`, `test_pipeline_api`, and
   `test_coordinator_api` — same principles: class-level resources
   where safe, injected intervals over fixed sleeps, no assertion
   changes.

## Constraints

- No test may change its assertions or lose isolation.
- Production code behaviour must not change; only test-side use of
  existing injection points (or new, documented, test-only seams).
- Keep everything process-parallel-safe: no shared mutable state
  across tests within a module beyond what already exists, and no
  reliance on test execution order.
- Measure before and after per module; record numbers in PROGRESS.md.

## Tests

- All tests in the touched modules must pass unchanged.
- Any new test-only seam needs a unit test proving production defaults
  are unaffected.

## Acceptance criteria

- The six modules above together run in materially less time than the
  ~25s baseline (target: under ~15s combined), all tests passing.
- PROGRESS.md records the before/after per-module numbers.
- No production behaviour changes.

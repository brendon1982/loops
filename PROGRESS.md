# Progress

## State

All four acceptance criteria are implemented and verified.

### 1. Shutting down RalphMan stops any running feeder
* `ralphman/server.py`: `main()` now calls `shutdown_all()` in a `finally`
  block, which stops the feeder and any running loop on exit.

### 2. Stopping any running feeder stops any running loop
* `ralph_feeder.py`: the loop is started with `Popen` and its pid is written
  to `ralphman/loop.pid` (cleared when the loop exits).
* `ralphman/server.py`:
  * `feeder_stop()` also kills the pid in `loop.pid` (with `taskkill /T /F`
    on Windows) - including the case where the feeder already died and the
    loop was orphaned.
  * `/api/feeder/stop` now calls `stop_feeder_and_loop()`.
  * `/api/feeder/status` reports `loopRunning`.
  * Fixed `_pid_alive()` on Windows: `tasklist` output contains stray
    non-UTF-8 bytes, so it is now decoded with `errors="replace"` (it
    previously raised `UnicodeDecodeError`/returned `None` and reported
    every pid as dead).

### 3. Edit goal pane/card is full available height
* `ralphman/static/css/layout.css`: `.view` now uses `align-items: stretch`
  and `height: 100%`; `.view > .panel { height: 100% }` so the editor panel
  (and the goals list panel) fill the view.

### 4. Loop history card under logs takes full available height
* Same layout change as above, plus `ralphman/static/css/components.css`:
  `.item-list` now uses `min-height: 0` instead of `max-height: 60vh` so it
  flexes to fill the panel with its own scrollbar.

### Test fix
* `ralphman/tests/feeder.test.js`: the "clears the log output and resets the
  offset" test now awaits the async clear handler (the harness `click()` is
  fire-and-forget), fixing the previously failing test.

## Verification (this iteration)
* `node ralphman/tests/run-all.js` - **4/4 test files passed** (was 3/4).
* `python -m py_compile ralphman/server.py ralph_feeder.py` - OK.
* Live process checks on Windows:
  * `stop_loop()` kills a tracked child process tree.
  * `stop_feeder_and_loop()` kills both a fake feeder and its loop child.
  * `feeder_stop()` kills an orphaned loop when the feeder is already gone.
  * `_pid_alive()` correctly detects live and dead pids.

## Next

None - goal achieved.

# Goal: Re-land goal 06 (reliable shutdown) with the startup bug fixed

The goal-06 implementation was committed (`d46be2e`) and then fully
reverted (`c837088`) because it broke server startup. The implementation
was correct except for one bug. This goal: re-land it with the bug
fixed, and commit.

## What happened (context)

Commit `d46be2e` ("Goal 06: reliable shutdown — SIGTERM handler,
idempotent shutdown_all, atexit backstop") added:

- `ralphman/processes.py`: idempotent `shutdown_all()` guarded by
  `_shutdown_lock` / `_shutdown_done`, with the real work moved into
  `_shutdown_all_once()`.
- `ralphman/server.py`: `install_shutdown_handlers(server)` registering
  a SIGTERM handler (raises `SystemExit(0)` so the `finally` block in
  `main()` runs the clean shutdown) plus an `atexit` backstop;
  `main()` catches `(KeyboardInterrupt, SystemExit)`.
- Tests: idempotency (`test_shutdown_all_twice_is_safe`), handler
  registration (`ShutdownHandlersTest`), and a `test_module_split.py`
  name-list update.
- A drive-by fix in `ralphman/agent/sinks.py` (corrected `sys.path`
  insert depth).

**The bug**: `install_shutdown_handlers()` accepted a `server`
argument and, when given one, called `server.shutdown()` immediately.
`main()` passed the freshly constructed `ThreadingHTTPServer` to it
*before* `serve_forever()`. `BaseServer.shutdown()` stops
`serve_forever()`, so the server shut itself down the instant it
started: it printed the serving line and exited within milliseconds.
The tests missed it because they tested the helper in isolation and
stubbed `ThreadingHTTPServer` in `MainArgsTest`.

## What to do

1. **Revert the revert**: `git revert --no-edit c837088` (the revert
   of "Goal 06 ..."). This re-applies the goal-06 changes. Resolve any
   conflicts trivially (the tree should be at the same state as
   `d46be2e` for the affected files).

2. **Apply the one-line fix**: remove the eager `server.shutdown()`
   call from `install_shutdown_handlers()`. The cleanest form: drop
   the `server` parameter entirely — the function's job is only to
   register the SIGTERM handler and the atexit backstop. The SIGTERM
   handler raising `SystemExit` is sufficient to unwind
   `serve_forever()` and reach the `finally` block in `main()`; no
   explicit `server.shutdown()` call is needed anywhere. Update
   `main()` to call `install_shutdown_handlers()` with no argument,
   and update the docstrings accordingly.

3. **Add a regression test** that would have caught the bug: construct
   a real `ThreadingHTTPServer` (on an ephemeral port), call
   `install_shutdown_handlers()`, and assert that `serve_forever()`
   actually blocks (e.g. run it on a thread, assert it is still alive
   after a short sleep, then stop it via `server.shutdown()` from the
   test and join). Keep it fast and deterministic.

4. **Run the full test suite** (`run_tests.py`) and make sure it
   passes.

5. **Commit** with a message like:
   `Goal 06 (re-land): reliable shutdown — SIGTERM handler, idempotent shutdown_all, atexit backstop; fix startup bug (no eager server.shutdown())`

## Constraints

- **Do NOT launch the web server** (`python server.py` / `ralphman.sh`)
  at any point. Verification is exclusively via the test suite: the
  regression test proves `serve_forever()` blocks after handler
  installation, which is the startup guarantee. If you are tempted to
  start the server to "check it works", don't — the tests cover it.
- Do not change the shutdown *order* in `shutdown_all()`; the
  idempotency guard and `_shutdown_all_once()` split from `d46be2e`
  stay as they are.
- Do not change the SIGTERM handler's `SystemExit(0)` mechanism or the
  `atexit` backstop.
- Keep the `sinks.py` path fix from `d46be2e`.
- Stdlib only (`signal`, `atexit`).

## Acceptance criteria

- [ ] The revert of `c837088` is applied (goal-06 changes are back).
- [ ] `install_shutdown_handlers()` no longer stops the server; the
      regression test proves `serve_forever()` blocks after handler
      installation (verified via tests only — the web server was never
      launched).
- [ ] A regression test proves `serve_forever()` blocks after handler
      installation.
- [ ] Full test suite passes.
- [ ] A single commit lands the re-land plus the fix.
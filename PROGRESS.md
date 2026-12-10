# Progress

## Goal: Re-land goal 06 (reliable shutdown) with the startup bug fixed

Status: COMPLETE

1. Reverted the revert (`git revert --no-edit c837088`) — re-applied the
   goal-06 changes. One trivial conflict in `ralphman/agent/sinks.py`
   (the sys.path fix from `d1e5d4f` vs. the same fix from `d46be2e`);
   kept the HEAD version (identical three-dirname fix).
2. Applied the fix in `ralphman/server.py`:
   - `install_shutdown_handlers()` no longer takes a `server` argument
     and no longer calls `server.shutdown()` eagerly. It only registers
     the SIGTERM handler (raises `SystemExit(0)`) and the atexit
     backstop. Docstring updated.
   - `main()` calls `install_shutdown_handlers()` with no argument.
3. Regression test `test_serve_forever_blocks_after_handler_installation`
   in `ralphman/tests/test_server.py` (`ShutdownHandlersTest`): builds a
   real `ThreadingHTTPServer` on an ephemeral port, runs `serve_forever()`
   on a thread, installs the handlers, asserts the thread is still alive
   after 0.2s, then stops via `server.shutdown()` and joins. Replaces the
   old `test_server_shutdown_is_called_when_given` test.
4. Verification (tests only — the web server was never launched):
   - `python -m unittest ralphman.tests.test_server` — 34 tests OK.
   - `python run_tests.py` — 11/11 test files passed, 43 passed / 0 failed.
5. Committed the re-land plus the fix as a single commit.
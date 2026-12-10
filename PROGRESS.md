# Progress

## Goal 06 — Reliable shutdown (SIGTERM handling + atexit backstop)

Status: **COMPLETE — verified, ready to commit.**

### What was done (all changes present in the working tree, uncommitted)

1. **SIGTERM handler** — `ralphman/server.py::install_shutdown_handlers()`:
   - Registers a SIGTERM handler that raises `SystemExit(0)` so
     `serve_forever()` unwinds into `main()`'s `finally` block, which runs
     `processes.shutdown_all()`. The handler never raises anything else.
   - `signal.signal` is wrapped in `try/except (ValueError, OSError,
     AttributeError)` so it is safe on non-main threads / platforms
     without SIGTERM.
   - `main()` calls `install_shutdown_handlers(server)` and catches
     `(KeyboardInterrupt, SystemExit)` while keeping the original
     "RalphMan shutting down." log line.

2. **Idempotent `shutdown_all()`** — `ralphman/processes.py`:
   - Module-level `_shutdown_lock` + `_shutdown_done` flag; only the
     first call runs `_shutdown_all_once()`. Shutdown order inside
     `_shutdown_all_once()` is unchanged.

3. **atexit backstop** — `install_shutdown_handlers()` registers
   `processes.shutdown_all` with `atexit`, so any normal interpreter exit
   (including `sys.exit()` from the signal handler) runs the shutdown
   work exactly once.

4. **Platform note** — documented in the `server.py` module docstring:
   clean path covers Ctrl+C, SIGTERM (POSIX) and normal exits; Windows
   console-close / `taskkill /F` cannot be caught (accepted limitation —
   per-message commit in `chats.py::add_message` keeps persisted data).

### Tests

- `ralphman/tests/test_server.py`:
  - `test_shutdown_all_twice_is_safe` — idempotency.
  - `ShutdownHandlersTest` — SIGTERM handler installed, raises
    SystemExit, atexit backstop registered, `server.shutdown()` called
    when a server is passed.
- `ralphman/tests/test_module_split.py` updated to expect
  `_shutdown_all_once`.

### Verification (this iteration)

- Full suite: `python run_tests.py` → **total PASS** (tests, feeder,
  tools, ralphman, loop, js — 48s).

### Remaining step

- Commit the working-tree changes (goal fully achieved and verified).
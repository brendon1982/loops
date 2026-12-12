# Progress — Goal 90: Isolate test logging from the production server log

## Iteration 2 — COMPLETE

### Mechanism chosen: option (a) — redirect, don't suppress

Tests never point the root file handler at the production
`data/server.log`:

- Tests that need logging configured call `paths.configure()` with a
  temp data dir first, so `paths.SERVER_LOG` resolves inside the
  throwaway dir (file-handler path stays covered by
  `test_logging_setup.py`, unchanged).
- Tests that need no logging simply never call `setup_logging()`;
  `logging.lastResort` keeps WARNING+ records visible on stderr, so
  deliberate crash injections stay diagnosable.

### Changes

1. **`ralphman/tests/server_helpers.py`** — added `logging_setup` to
   the shared imports so test modules can use the reset seam.
2. **`ralphman/tests/test_server_configure.py` (`MainArgsTest`)** —
   the only test that invokes `server.main()` (which calls
   `setup_logging()`):
   - setUp/tearDown now snapshot and fully restore root handlers,
     root level, `logging_setup._configured`, and
     `threading.excepthook`; `reset_logging()` runs in setUp.
   - `test_no_flags_keeps_defaults` (which resolves the real default
     data dir) neutralizes `setup_logging` via
     `mock.patch.object(logging_setup, "setup_logging", ...)` for that
     one test; its assertions are unchanged.
3. **New `ralphman/tests/test_logging_isolation.py`** (220 lines):
   - `ProductionLogUntouchedTest`: a deliberate-crash-style
     `logger.error` with logging redirected to a temp dir leaves the
     production log byte-for-byte unchanged; with no logging
     configured at all, an error record neither creates nor grows the
     production log.
   - `LastResortVisibilityTest`: with zero root handlers, WARNING+
     reaches stderr via `logging.lastResort`; INFO is dropped.
   - `ServerMainIsolationTest`: after `server.main()` with a temp
     data dir, no root handler points at the production log.

### Verification (all run this iteration)

- `test_server_configure` alone: 15 tests OK; `data/server.log`
  md5 unchanged (`0e1b70ce...`, 6126 lines) — previously this module
  grew the log by 4 lines.
- `test_subsystem_crash_logging`, `test_turns`, `test_excepthook`,
  `test_logging_setup`: 35 tests OK; production log md5 unchanged.
- `test_logging_isolation`: 5 tests OK; production log unchanged.
- Full suite via `run_tests_parallel.py`: **1943 tests, 0 failures,
  VERDICT: PASS**; `data/server.log` md5 identical before and after
  the entire run — the suite no longer writes to the production log.
- Touched files well under the 500-line limit (220 / 333 / 35).
- Production behavior untouched: `server.py` and
  `logging_setup.py` were not modified.

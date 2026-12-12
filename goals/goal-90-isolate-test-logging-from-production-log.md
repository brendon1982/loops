# Goal 90 — Isolate test logging from the production server log

## Context

`data/server.log` is polluted with test-suite noise. The log currently
contains, interleaved with real production records:

- Deliberate crash injections from `test_subsystem_crash_logging.py`
  and `test_turns.py` (`KeyboardInterrupt: hard crash`,
  `RuntimeError: worker exploded`, `loop exploded`, `lifecycle
  exploded`) — goal 76's tests raise these on purpose to prove the
  crash-visibility logging works.
- `sqlite3.OperationalError: unable to open database file` from the
  consumer threads reading test-context DB paths.
- Repeated `serving on` / `shutting down` pairs from tests that boot
  the HTTP server in-process.

The result: the production log is untrustworthy. A real crash cannot
be told apart from a test's deliberate one without reading every
traceback.

### Root cause

`logging_setup.setup_logging()` attaches a `RotatingFileHandler` to
the **root logger** pointing at `paths.SERVER_LOG` (the real
`data/server.log`). The guard is a module-level `_configured` flag,
and `paths.SERVER_LOG` is resolved at call time. When the test suite
runs in a process where logging was configured (or where a test
triggers configuration), every `logger.error(...)` / excepthook record
the tests emit — including the deliberate crash injections — is
written to the production log file.

### Why isolation is safe (verified)

Python's logging has a built-in fallback: when **no** handler is
configured, `logging.lastResort` (a `_StderrHandler`, level WARNING)
still emits WARNING/ERROR/CRITICAL records to stderr. Verified
empirically: with zero root handlers, `logger.error(...)` prints to
stderr. So if tests simply do not configure the file handler:

- WARNING+ records (the deliberate crash injections) **still appear in
  test output** — tests stay diagnosable.
- They **stop writing to `data/server.log`** — the file handler is the
  polluting component.
- INFO/DEBUG records are dropped (below `lastResort`'s threshold),
  which is fine for tests.

### Caveat

`lastResort` only fires when there are **no handlers at all**. If any
test leaves a handler attached to the root logger (e.g.
`test_excepthook.py` does `root.addHandler(handler)`), `lastResort` is
bypassed for that process and records go wherever that handler points.
The fix must ensure tests do not leave a root handler attached, or the
isolation is partial.

## What to do

### 1. Decide the isolation mechanism

Pick one and document the choice:

- **(a) Redirect, don't suppress:** tests call `paths.configure()`
  with a temp data dir *before* any logging setup, so
  `paths.SERVER_LOG` resolves inside the temp dir. The file handler
  still exists (tests can assert on it) but writes to a throwaway
  file. This is the least invasive and keeps `test_logging_setup.py`
  working unchanged.
- **(b) Suppress file logging under tests:** `setup_logging()` skips
  the `RotatingFileHandler` when running under the test runner (e.g.
  an env var or a `paths` flag). Simpler, but loses the ability to
  assert on file output in tests.

Prefer (a) unless it proves awkward — it preserves test coverage of
the file-handler path.

### 2. Ensure no root-handler leakage

Audit the test suite for tests that attach handlers to the root logger
and do not remove them (`test_excepthook.py` is the known one; it
already saves/restores — verify the restore is complete). Any test
that leaves a root handler attached defeats `lastResort` isolation.
Use the existing `reset_logging()` seam where appropriate.

### 3. Tests

- A test that runs the deliberate-crash tests (or a representative
  subset) and asserts that `paths.SERVER_LOG` (the *production* path)
  was **not** written to — i.e. the production log stays clean when
  tests run.
- A test asserting WARNING+ records still reach stderr (or the test
  output) when the file handler is not configured — i.e. the
  `lastResort` path works, so tests remain diagnosable.
- No existing test may be deleted or weakened. `test_logging_setup.py`
  must keep passing (it exercises the file-handler path directly).

## Constraints

- Do not change production logging behavior: `server.py` must still
  get the rotating file handler + stderr mirror exactly as today.
- Do not weaken `test_logging_setup.py` or `test_excepthook.py`.
- Follow the failure-logging discipline (goal 77) for any new swallow.
- Keep touched files under the 500-line limit (AGENTS.md).

## Done when

- Running the test suite no longer writes to `data/server.log`; the
  production log contains only real server records.
- Test output still surfaces WARNING+ records (via `lastResort` or an
  explicit test handler), so deliberate crash injections remain
  visible to whoever runs the tests.
- New isolation tests pass; full suite green.
- Commit with a concise message naming the mechanism chosen.

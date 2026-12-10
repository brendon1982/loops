# Goal: Parallel test runner — shard Python test suites across processes

Make the repository's Python test suites run in parallel across worker
processes, cutting the wall-clock time of a full `run_tests.py` run
roughly in proportion to the number of cores, without changing what any
test asserts.

## Context — the problem

`run_tests.py` runs six suites strictly sequentially, each in its own
subprocess. The `ralphman` suite alone takes ~40-55 seconds. Profiling
(show in `investigations/time_ralphman_modules.py` and
`investigations/profile_board.py`) established:

- The suite is ~470 tests across 21 modules in `ralphman/tests/`, plus
  `tests/`, `tools/`, `shared/tests/`, `ralphman/loop/tests/`, and
  `test_ralph_feeder.py`.
- The slowness is I/O-bound: SQLite connection churn, real HTTP servers,
  real threads, and poll loops — not CPU. Process-level parallelism is
  therefore close to a free win.
- **The suite is already process-parallel-friendly by design**: every
  test module creates its own temp dirs and monkey-patches module
  globals (`paths.configure`, `sse.sse_shutdown`,
  `board_api.CARD_POLL_INTERVAL`, `chat_api.chat_engine.run_chat_turn`,
  etc.) at module scope. That is safe across *processes* and fatal
  across *threads*.
- The migration tests share a schema *registry* within a process (see
  the comment in `ralphman/tests/test_board_migrations.py`), which is
  another reason the right granularity is **one test module per worker
  task**, never in-process thread parallelism.

## What to build

1. **A parallel runner** (new module, e.g. `run_tests_parallel.py`, or
   an opt-in `--parallel/-j N` flag on `run_tests.py`):
   - Discover every Python test module in the repository's suites
     (`tests/`, `tools/`, `shared/tests/`, `ralphman/tests/`,
     `ralphman/loop/tests/`, `test_ralph_feeder.py`).
   - Shard the module list across `N` worker processes
     (`multiprocessing` or `concurrent.futures.ProcessPoolExecutor`;
     default `N = os.cpu_count()`).
   - Each worker runs its assigned modules via
     `unittest` in a fresh subprocess (or fresh process pool task) with
     the same `cwd`/`sys.path` setup the current suites use, so module
     imports behave identically to today.
   - Collect per-module pass/fail and timing; print a summary table
     (module, status, seconds) plus a total, and exit non-zero if any
     module fails.
2. **Keep the sequential path working**: `run_tests.py` must remain
   usable unchanged (the parallel runner is additive, or an opt-in
   flag). Do not delete or restructure the existing suites.
3. **Deterministic sharding**: sort module names before sharding so
   runs are reproducible; balance shards by count (weights optional).
4. **Windows-safe**: the repo targets Windows (`.cmd` files, `cmd /c`
   shells). Use the `spawn` start method explicitly if relying on
   `multiprocessing`, and make sure worker stdout/stderr is captured
   and reported per module rather than interleaved.

## Constraints

- No test may change its assertions or its isolation model. This goal
  is about *how* tests are scheduled, not what they do.
- Do not introduce in-process (thread) parallelism anywhere.
- The JS suite (`ralphman/tests/run-all.js`) is out of scope; leave it
  sequential (it can be run as one "suite" task by the parallel
  runner).
- Respect the existing per-suite `cwd` conventions in `run_tests.py`
  (the `ralphman` suite discovers from inside `ralphman/` because that
  directory is not an importable package).

## Tests

- The runner itself needs tests (e.g. `test_run_tests_parallel.py`):
  sharding logic (all modules assigned exactly once, deterministic
  order), summary formatting, and exit-code propagation on a failing
  dummy module.
- A full parallel run must produce the same pass/fail outcome as the
  sequential run on this repository.

## Acceptance criteria

- `python run_tests_parallel.py` (or `python run_tests.py --parallel`)
  runs every Python test module and reports per-module status and time.
- On a multi-core machine the total wall time is materially below the
  sequential total (target: at least 2x faster on 4+ cores).
- All existing tests still pass, unchanged.
- The sequential `run_tests.py` path still works exactly as before.

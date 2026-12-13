# Progress — Health aggregator and /api/health endpoint

## Status: COMPLETE — full suite passing

## What was built this iteration

### New modules
- `ralphman/health/aggregator.py` — `HealthAggregator`: subscribes to a
  `HealthBus`, stores the latest `HealthReport` per subsystem under a
  lock (lock held only for bookkeeping/shallow copy). Per-subsystem
  configurable staleness threshold (`stale_thresholds` dict +
  `set_stale_threshold()`) with `DEFAULT_STALE_AFTER = 120.0`.
  `snapshot()` returns `{status, generated_at, subsystems: {name:
  {status, published_at, stale, effective_status, data}}}`; a stale
  subsystem gets `stale: True` and `effective_status: "wedged"`;
  aggregate verdict is wedged > degraded > healthy (empty = healthy).
  Injectable `now` clock for tests.
- `ralphman/health_api.py` — `handle_health_get(handler, path, parsed)`
  reads ONLY `paths.health_aggregator` (no subsystem imports); absent
  aggregator degrades to an empty healthy snapshot.

### Wiring
- `ralphman/paths.py`: new `health_bus` and `health_aggregator` slots;
  both declared `global` in `configure()` and cleared there (covered
  automatically by `paths_snapshot.PATH_ATTRS`).
- `ralphman/scheduler_service/services.py`: `get_health_aggregator()`
  lazily builds the bus + aggregator into the paths slots; re-exported
  in `scheduler_service/__init__.py`.
- `ralphman/server.py`: `import health_api`; `/api/health` route in
  `do_GET`; `scheduler_service.get_health_aggregator()` called in
  `main()` at startup.
- `ralphman/health/__init__.py`: docstring updated (aggregator +
  staleness now in-package); `HealthAggregator` re-exported.
- `ralphman/tests/test_server_configure.py`:
  `test_no_flags_keeps_defaults` now patches `get_health_aggregator`.

### Tests (all passing)
- `ralphman/tests/test_health_aggregator.py` (15 tests): latest-report
  per subsystem, arbitrary data keys, empty snapshot, staleness →
  wedged (default + per-subsystem override + runtime setter +
  heartbeat clears staleness), verdict derivation, concurrent
  publishers/readers, end-to-end zombie-consumer heartbeat scenario.
- `ralphman/tests/test_health_api.py` (6 tests): HTTP snapshot shape
  incl. arbitrary `data` keys, stale → wedged verdict, empty and
  absent-aggregator graceful degrade, AST-based assertion that
  `health_api.py` imports no consumer modules.

## Debugging notes (for context)
- The bus dispatches subscriber callbacks on a worker thread, so tests
  must poll (`wait_for`) rather than assert immediately after publish.
- The fake-clock end-to-end test needs `stale_after` larger than the
  clock offset (publisher stamps with the real clock, ~10000s behind
  the fake clock) — hence `stale_after=20_000` there.
- `shared.network_guard` import in `test_health_api.py` requires the
  repo root on `sys.path` (added explicitly).

## Verification (this iteration)
- Targeted run: `python -m unittest ralphman.tests.test_health_aggregator
  ralphman.tests.test_health_api ralphman.tests.test_server_configure
  ralphman.tests.test_health_bus` — 51 tests, all OK.
- Full suite: `python run_tests_parallel.py` — 181 modules, 2195 tests,
  0 failures (VERDICT: PASS).
- Committed all changes.

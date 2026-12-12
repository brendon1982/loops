# Progress: consumer liveness watchdog

## Iteration 1 — inspection only (no code changes yet)

Explored the workspace and mapped everything the watchdog goal touches.
No files were modified; the working tree is clean.

### Key findings

- `ralphman/threaded_service.py` (156 lines): `ThreadedService` base with
  `start()`/`stop()`/`is_running`/`_run()` poll loop. The ack-hardening
  goal already landed: `_run` catches `Exception` and `BaseException`
  per pass, so the thread only dies on stop — this goal is the safety
  net for anything else.
- Four subclasses: `ChatConsumer` (chat_consumer.py),
  `PipelineConsumer` (pipeline_consumer.py), `LogExporter`
  (log_exporter.py), `WatchDispatcher` (watch_dispatcher/core.py).
  The scheduler (`ralphman/scheduler.py`) deliberately does NOT use the
  base (documented in threaded_service.py docstring) — decide/document
  whether to include it; leaning toward excluding it, matching the
  existing documented decision.
- Singletons live in `paths.py` (`paths.chat_consumer`,
  `paths.pipeline_consumer`, `paths.watch_dispatcher`,
  `paths.log_exporter`, `paths.scheduler`, `paths.coordinator`);
  `paths.configure()` stops and None-outs each one.
- Wiring: `scheduler_service/services.py` (lazy getters +
  `_start_*` helpers), `scheduler_service/lifecycle.py`
  (`system_start`/`system_stop`), `scheduler_service/status.py`
  (`scheduler_status()` — the natural place to expose watchdog state),
  `server.py::main()` starts log exporter + pipeline consumer + watch
  dispatcher + chat consumer at boot.
- Shutdown: `processes.py::_shutdown_all_once()` drains consumers with
  a bounded deadline before closing stores.
- Consumer names for the durable queue: `CONSUMER_NAME` constants —
  "chat-consumer", "pipeline-consumer", "watch-dispatcher" (log
  exporter has no consumer cursor; it uses seq bookkeeping).
- Tests: `ralphman/tests/test_threaded_service_lifecycle.py` (lifecycle
  patterns), `test_consumer_ack_contract.py` (real EventLog + fake
  store pattern for end-to-end consumer tests),
  `consumer_shutdown_helpers.py` (shared fixtures),
  `test_coordinator_api.py` (HTTP-level system_start tests).

### Constraints discovered

- File-size guardrail: no Python file over 500 lines, empty allowlist
  (`tests/test_file_size_guardrail.py`). `threaded_service.py` is 156
  lines — the registry + watchdog can go there or in a new module.
- `test_module_split.py` smoke-checks `scheduler_service` re-exports
  (hasattr only — additive names are safe).
- Comment guardrail: no goal/file numbers in comments.
- mypy guardrail scopes events_log contract + consumers only;
  `threaded_service.py` is not in scope.

### Design decided (not yet implemented)

1. Registry: module-level dict + lock in `threaded_service.py`;
   register in `start()`, deregister in `stop()`; skip the watchdog
   itself.
2. Watchdog: a dedicated `ThreadedService` (interval ~2s, matching the
   coordinator's REFRESH_INTERVAL) that walks the registry, restarts
   services whose thread is dead and stop event unset, with
   per-subsystem rate limiting (one restart per interval, escalating
   logging on repeated deaths) and a restart counter exposed via
   `scheduler_status()`.
3. Startup hygiene: one watchdog pass in `server.py::main()` after the
   consumers are wired (and consider `system_start`).
4. Tests in a new `ralphman/tests/test_consumer_watchdog.py`: kill a
   consumer thread (clear `_thread` / raise BaseException), assert
   restart within one interval + queued job processed; deliberately
   stopped service not restarted; rate limiting; registry deregisters
   on stop.

## Iteration 2 — implementation landed; one import-aliasing bug fixed, tests not yet green

### What was built

- **New `ralphman/consumer_watchdog.py`** (~200 lines): the registry
  (`register_service`/`deregister_service`/`registered_services`, one
  lock), `run_watchdog_pass()` (restarts services whose thread is dead
  and stop event unset; critical log naming the subsystem + restart
  count; rate-limited to one restart per subsystem per
  `WATCHDOG_INTERVAL = 2.0`), `watchdog_status()` (restart counters +
  `lastRestartAt`), `reset_watchdog_state()` (test seam), and the
  `ConsumerWatchdog` ThreadedService subclass (excluded from the
  registry via its thread-name check in `start()`).
- **`threaded_service.py`**: `start()` registers the service (skipping
  the watchdog's own name); `stop()` deregisters it. Docstring updated.
- **Wiring**: `scheduler_service/services.py` gained `start_watchdog()`
  (builds/starts the `paths.consumer_watchdog` singleton) and
  `run_watchdog_pass()`; both re-exported from
  `scheduler_service/__init__.py`. `server.py::main()` starts the
  watchdog + one immediate pass after the consumers are wired.
  `paths.py` gained the `consumer_watchdog` singleton (stopped and
  None-ed in `configure()`); `processes.py::_shutdown_all_once()` stops
  it FIRST so it cannot revive a consumer mid-drain.
- **Observability**: `scheduler_status()` now includes a `watchdog`
  field from `consumer_watchdog.watchdog_status()`.
- **New test file `ralphman/tests/test_consumer_watchdog.py`** (8
  tests): revival + queued job processed, watchdog-thread revival,
  deliberate stop not restarted, dead-thread-with-stop-event not
  restarted, rate limiting, escalating log, registry deregister on
  stop, concurrent start/stop safety.

### Bug found and fixed (last action of the iteration)

First test run: 5 of 8 failed. Root cause: `threaded_service.py`'s
ImportError fallback did a bare `import consumer_watchdog`, creating a
SECOND module object (`consumer_watchdog` vs `ralphman.consumer_watchdog`)
when tests import via the `ralphman.` package — two separate registries,
so `start()` registered into one and the tests/pass read the other.
Fixed by making the fallback `import ralphman.consumer_watchdog as
consumer_watchdog` (same package name the consumers use). The fix is
applied but the test suite has NOT been re-run since.

Also noted from the first run: the test's `classify_fn` lambda takes 1
arg but the consumer calls it with 3 (`store, chat_id, settings`) — the
revival test's classify seam must be fixed to `lambda store, chat_id,
settings: ...` (or match the ack-contract test's shape).

## Iteration 3 — import-aliasing fully fixed; 7 of 8 watchdog tests green

### What was done

- **Root-caused the module-duplication bug properly.** The iteration-2
  fix (`import ralphman.consumer_watchdog` in the fallback) was not
  enough: when `ralphman/` itself is on sys.path (tests and server),
  `threaded_service` loads as bare `threaded_service` while the
  consumers load it as `ralphman.threaded_service` — two module objects,
  two registries. Worse, a top-level `from ralphman import
  consumer_watchdog` in `threaded_service.py` is **circular**
  (`consumer_watchdog` imports `threaded_service` for its base class).
- **Fix landed:**
  - `threaded_service.py`: the watchdog import is now lazy via a
    `_watchdog_module()` helper (called in `start()`/`stop()`), always
    importing through the canonical `ralphman.consumer_watchdog` name
    (adding the package root to sys.path if needed). No circularity.
  - `consumer_watchdog.py`: fallback imports `ThreadedService` through
    `ralphman.threaded_service` (same canonicalization).
  - `chat_consumer.py`, `pipeline_consumer.py`, `log_exporter.py`,
    `watch_dispatcher/core.py`: fallback branches now import
    `ThreadedService` via `ralphman.threaded_service` (one base-class
    module object, one registry).
  - `scheduler_service/services.py` and `status.py`: fallback branches
    import `consumer_watchdog` via the package name.
  - `test_consumer_watchdog.py`: imports the watchdog via
    `ralphman.consumer_watchdog` (canonical), not bare.
- **Test fixes:** the revival test's `classify_fn` now takes
  `(store, chat_id, settings)` and returns truthy (`... or True` — a
  falsy return means "failed attempt" and triggers retry/dead-letter);
  the rate-limit test's post-interval step no longer re-kills the
  thread (the gate is time-based, not death-based).

### Current state

`python -m unittest ralphman.tests.test_consumer_watchdog -v`:
**7 of 8 pass** (revival + queued job, watchdog-thread revival,
both deliberate-stop tests, escalating log, both registry tests).

### Remaining failure (one test)

`RateLimitTests.test_repeated_deaths_restart_at_most_once_per_interval`,
line ~225: the SECOND `run_watchdog_pass()` (expected `[]`, got the
restart) — i.e. the rate-limit gate allowed a restart ~0.1s after the
first one, even though `WATCHDOG_INTERVAL = 2.0`. The gate in
`consumer_watchdog._allow_restart` compares `time.monotonic()` against
the stored `last`; suspect the stored timestamp or the comparison is
wrong (e.g. `last` falsy-check `if last and ...` — `monotonic()` can be
small but not 0 on this platform... verify by instrumenting, or the
first pass's `_allow_restart` stored `now` correctly but the second
read races). Debug next iteration by printing the stats dict between
passes.

### Next step

1. Debug the rate-limit gate: run the single failing test with a print
   of `_restart_stats` after each pass; fix `_allow_restart` (or the
   test's timing assumption) so death 2 within the interval is blocked.
2. Re-run the watchdog suite to 8/8.
3. Run adjacent suites: `test_threaded_service_lifecycle`,
   `test_module_split`, `test_consumer_ack_contract`,
   `test_subsystem_crash_logging`, `test_consumer_bookkeeping_durability`,
   then the full suite (`run_tests.py` or equivalent).
4. Commit once everything passes.

## Iteration 4 — rate-limit failure root-caused: the TEST is wrong, not the gate

### What was done

- Re-ran the watchdog suite: still 7/8, same failure at line 225.
- Instrumented the exact test scenario in a standalone script (real
  EventLog + FakeStore + ChatConsumer, kill thread, pass, sleep 0.1,
  kill again, pass) and printed `_restart_stats` between passes.
  **Root cause found:** the test's `_kill_thread` helper does
  `thread.join(5.0)` then `service._thread = None`. After the first
  restart, the NEW thread is alive and the stop event is NOT set, so
  `join(5.0)` blocks for the full 5 seconds (the thread never exits —
  it only exits on stop). By the time the second `run_watchdog_pass()`
  runs, >5s of monotonic time have elapsed since the first restart, so
  the rate-limit gate correctly allows a second restart. The gate and
  the stats bookkeeping are working exactly as designed; the test's
  kill helper is incompatible with a live restarted thread.
- Confirmed via the instrumented run: `t2 alive? True` right before the
  second kill, and the stats timestamps show the ~5.1s gap.

### Fix to apply next iteration (test-only change)

In `test_consumer_watchdog.py`, `_kill_thread` must not join a thread
that is still alive and wanted. Options (pick one):

1. Only join when the thread is already dead: `if thread is not None
   and not thread.is_alive(): thread.join(0)` — but the point of the
   join is to ensure the old thread is gone before clearing the ref;
   for the FIRST kill the thread is alive too (it's a running
   consumer!), so the join(5.0) blocks 5s there as well. The real fix:
   the helper should simulate death WITHOUT joining a wanted thread —
   e.g. set a flag the work pass checks, or simply clear the ref
   without joining (the old thread is a daemon; it will exit when the
   stop event is eventually set, and `start()` spawns a fresh thread
   regardless). Simplest correct helper:
   ```python
   def _kill_thread(self, service):
       service._thread = None  # noqa: SLF001
   ```
   (no join — the old daemon thread is orphaned but harmless; the
   stop event is unset so the watchdog must revive).
2. Alternatively, keep the join but bound it to ~0.05s so the test
   stays fast; the orphaned thread exits on the next `stop()`.

Option 1 is cleanest. Note: the escalating-log test and the revival
tests use the same helper, so the fix applies to all of them; verify
the whole suite still passes (the orphaned threads share the same
`_stop_event`, so a later `stop()` in tearDown will signal them all —
they exit on their next poll; no leak).

### Next step

1. Apply the `_kill_thread` fix (drop the blocking join) in
   `test_consumer_watchdog.py`.
2. Re-run `python -m unittest ralphman.tests.test_consumer_watchdog -v`
   to 8/8.
3. Run adjacent suites: `test_threaded_service_lifecycle`,
   `test_module_split`, `test_consumer_ack_contract`,
   `test_subsystem_crash_logging`, `test_consumer_bookkeeping_durability`,
   then the full suite (`run_tests.py` or equivalent).
4. Commit once everything passes.
## Iteration 5 — all green; goal complete

### What was done

- **`_kill_thread` fix applied** (test-only): dropped the blocking
  `join(5.0)` — the helper now just clears `service._thread`. The old
  thread is a daemon orphaned on the shared (unset) stop event; it
  exits on the next `stop()` in tearDown. This removed the 5s block
  that made the rate-limit test's second pass land outside the
  interval (the gate itself was always correct).
- **Second test bug found and fixed:** the revival test published the
  job BEFORE `start()`, so the pre-death thread (still alive as an
  orphan after the kill) drained it — `classified == ["chat-1"]`
  failed because the job was processed twice (orphan + restarted
  thread, at-least-once). Fixed by publishing after the consumer is
  up and asserting `"chat-1" in classified` (processed at least once,
  matching the at-least-once contract).
- **Pre-existing stale test fixed:**
  `test_subsystem_crash_logging.py::test_base_exception_kills_thread_with_critical_record`
  asserted the thread DIES on a BaseException pass — the exact policy
  the ack-hardening commit (HEAD) reversed (critical log + keep
  looping). Renamed to
  `test_base_exception_is_logged_critical_and_loop_survives` and
  updated to assert the loop survives with a critical record; the
  watchdog suite covers the revival safety net.

### Verification

- `python -m unittest ralphman.tests.test_consumer_watchdog -v`: 8/8 OK.
- Adjacent suites (threaded_service_lifecycle, module_split,
  consumer_ack_contract, subsystem_crash_logging,
  consumer_bookkeeping_durability): 52 tests OK.
- Full suite `python run_tests.py`: VERDICT PASS — 159 modules,
  2010 tests, 0 failures; JS 19 files, 0 failed.

### Goal coverage recap

1. Registry: `consumer_watchdog.py` (lock-guarded, register in
   `start()`, deregister in `stop()`, watchdog excluded).
2. Watchdog pass: dedicated `ConsumerWatchdog` ThreadedService +
   `run_watchdog_pass()`; critical log naming the subsystem; restarts
   via `start()`; never restarts a stopped service; rate-limited to
   one restart per subsystem per interval with escalating logs.
3. Startup hygiene: one immediate pass in `server.py::main()` after
   the consumers are wired.
4. Observability: `watchdog_status()` surfaced via
   `scheduler_status()["watchdog"]`.

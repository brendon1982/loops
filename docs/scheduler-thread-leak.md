# The watch-dispatcher thread that outlives its test (SQLite leak)

Investigation of the post-summary `sqlite3.OperationalError: unable to open
database file` tracebacks seen on full-suite runs, and of the
`PytestUnhandledThreadExceptionWarning` warnings attributed to
`src/ralphman/tests/scheduler/test_scheduler_crash_stamp.py`. These are two separate
phenomena with two separate causes; only the first is a real leak.

## Symptom 1: post-summary dispatcher tracebacks (the real leak)

Full-suite logs show, *after* pytest's final summary line, one or two
blocks of:

```
watch dispatcher: work pass raised
Traceback (most recent call last):
  File ".../ralphman/threaded_service.py", line 245, in _run
    self._work_once()
  File ".../ralphman/watch_dispatcher/core.py", line 203, in _work_once
  File ".../ralphman/watch_dispatcher/core.py", line 242, in consume_once
  File ".../ralphman/events_log/store.py", line 151, in read_events
  File ".../tools/support/sqlite_conn.py", line 121, in connect
sqlite3.OperationalError: unable to open database file
```

Nothing attributes these to a test, which is why they were mysterious.

### Offending tests and thread

Reproduced with a module-scoped probe (run `test_coordinator_api` alone
with an `atexit` thread dump): **4 tests, 3 leaked
`ralphman-watch-dispatcher` daemon threads**, each followed within
~0.3 s of process exit by the exact traceback above. The leaking tests
are all in `src/ralphman/tests/coordinator/test_coordinator_api.py`:

- `test_system_start_stop_starts_both_components`
- `test_system_start_stop_is_idempotent`
- `test_system_start_recovers_stale_reviewing_feature`

(`test_coordinator_start_stop_and_status` only hits
`/api/coordinator/*` and leaks nothing.) The same leak was confirmed by
instrumented replay of `system_start()`/`system_stop()`: after the
module's `tearDown` completes, one `ralphman-watch-dispatcher` thread
is still alive, and a second interpreter exit reproduces the traceback.

### Mechanism

1. `POST /api/system/start` → `scheduler_service.system_start()`
   (`src/ralphman/scheduler_service/lifecycle.py`) starts the scheduler, the
   coordinator, the chat consumer, the card-link consumer **and the
   watch dispatcher** (`_start_watch_dispatcher()`).
2. `get_watch_dispatcher()` (`src/ralphman/scheduler_service/services.py`)
   builds the module-level dispatcher lazily from
   `paths.get_board_store()` / `paths.get_chat_store()` and caches it on
   `paths.watch_dispatcher`. The dispatcher's `EventLog` captures
   `db_path` **at construction**
   (`self.db_path = db_path or _default_db_path()`,
   `src/ralphman/events_log/store.py`) — it is pinned to the first test's
   sandboxed `paths.BOARD_DB_FILE`.
3. `DELETE /api/system/stop` → `system_stop()` stops the scheduler, the
   coordinator, the chat consumer and the card-link consumer — but
   deliberately **not** the dispatcher: the code comment says the
   consumer thread "is left running (it is cheap and idempotent — the
   sweep is the backstop, not the path)". In production that is fine:
   the process lives on.
4. The test's `tearDown` stops only `paths.scheduler` and
   `paths.coordinator`, restores the `paths` attribute snapshot (resetting
   `paths.watch_dispatcher` to `None`) and `rmtree`s the sandbox temp dir.
   The leaked thread keeps polling against the deleted directory.
5. Each subsequent work pass raises in `read_events`:
   `sqlite_conn.connect(..., mode="reader")` is a plain
   `sqlite3.connect(path)` on a path whose parent directory no longer
   exists → `unable to open database file`. The shared
   `ThreadedService._run` loop logs the pass at error level and keeps
   looping (`threaded_service.py`, the "survival policy"), so the thread
   survives and the error repeats until the interpreter exits. The log
   record goes to stderr **after** pytest has finished, and no pytest
   warning is produced — the suite stays green while a production
   service thread is crashing.

One thread per leaking test, because the `paths` snapshot restore between
tests resets `paths.watch_dispatcher`, so each `system_start` builds a
*new* dispatcher over that test's (later deleted) sandbox path.

### Recommended fix (test side; no production change needed)

The narrowest fix matches the module's existing teardown pattern: in
`test_coordinator_api.CoordinatorApiTest.tearDown`, also stop the
dispatcher that `system_start` started — i.e. snapshot/stop
`paths.watch_dispatcher` the same way `paths.coordinator` is handled:

```python
if paths.watch_dispatcher is not None:
    paths.watch_dispatcher.stop()
```

before the snapshot restore. `ThreadedService.stop()` is bounded and
deregisters from the watchdog, so this drains the thread deterministically.

Alternative/complementary options:

- Have `system_stop()` stop the dispatcher too (production behavior
  change — the current "leave it running" is deliberate and documented
  in `lifecycle.py`; out of scope for a test-leak fix, but worth a
  decision).
- A general guard: a per-module `tearDownModule` that asserts no
  `ralphman-*` service thread registered in the consumer-watchdog
  registry is still alive, turning this class of leak into an immediate
  module failure instead of a post-suite stderr traceback. The watchdog
  registry (`register_service`/`deregister_service`) already tracks
  every started `ThreadedService`, so it is the natural source for the
  assertion.

### Related leak found by the same probe (not in scope, flagged)

The same probe showed **three `chat-store-flush` timer threads still
alive at exit** after `test_coordinator_api` alone — `ChatStore`
instances constructed during the run (e.g. lazily by
`get_watch_dispatcher()` → `get_chat_store()`, or by the server handler)
are not closed by the module's `tearDown`, which only closes the
snapshot-restored `paths.chat_store`. Worth a follow-up investigation;
these threads are idle and do not currently produce tracebacks.

## Symptom 2: the PytestUnhandledThreadExceptionWarnings (not a leak)

The warnings attributed to
`test_scheduler_crash_stamp.py::test_crash_with_card_in_flight_stamps_failed_and_publishes`
(plus two in `test_subsystem_crash_logging.py` and one in
`CoordinatorCrashTest`) are **not** threads outliving their tests. They
are the crash-stamp tests' *intended* `KeyboardInterrupt` propagating
out of the deliberately-started service thread and hitting Python's
default `threading.excepthook` — no test installs
`threading.excepthook`, so pytest turns it into a warning. The thread
dies ~`poll_interval` after the test ends, so pytest misattributes the
warning to the *next* test that happens to be running. In production the
server installs an excepthook and the scheduler base logs critical and
re-raises by design; the tests simply never verify that contract. The
fix for these is test-side: either install a `threading.excepthook`
recorder in the crashing-service test bases, or assert the critical log
record (which those tests already do) and suppress the thread-exception
report for the deliberately-crashing threads.

## Evidence

- Module probe: `test_coordinator_api` alone → 4 passed, 3 live
  `ralphman-watch-dispatcher` threads at exit, traceback within ~0.3 s.
- Instrumented `system_start`/`system_stop` replay: dispatcher
  `is_running` still `True` after `system_stop`; thread alive after
  `tearDown`; `EventLog.db_path` pinned inside the (deleted) sandbox.
- Negative controls: `test_board_create_publish` + `test_events_contract`
  (construct `WatchDispatcher` but never call `start()`) produce zero
  tracebacks; `test_watch_dispatcher*`, `test_threaded_service_lifecycle`,
  and `test_consumer_shutdown_*` all stop their threads in `tearDown`
  and produce zero tracebacks.
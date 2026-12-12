# Goal 66 progress

## Iteration 1 (done)

- Read all five implementations; cataloged differences:
  - `chat_consumer.stop()` logs abandonment; `pipeline_consumer.stop()`
    and `watch_dispatcher.stop()` also log abandonment (same message,
    different label); `log_exporter.stop()` does NOT log abandonment and
    does a final `flush_once()` after joining (swallowing exceptions).
  - `watch_dispatcher.start()` runs a best-effort `_deliver_fired()`
    replay under the lock before spawning (goal 33).
  - Thread names: `ralphman-chat-consumer`, `ralphman-pipeline-consumer`,
    `ralphman-log-exporter`, `ralphman-watch-dispatcher`,
    `ralphman-scheduler`.
  - `scheduler.py` does NOT fit the pattern: its `_run` is a
    card-pick/run/apply lifecycle (not poll-and-work), `stop()` cancels
    an in-flight loop worker via `stop_current()` before joining, and it
    never logs abandonment. Decision: leave scheduler un-migrated.
- Step 2 (test gaps) closed: added
  `ralphman/tests/test_threaded_service_lifecycle.py` with 4 tests:
  - abandonment branch fires (blocking `_work_once`, bounded stop,
    stderr message asserted, `_thread` cleared);
  - no abandonment log on the well-behaved drain path;
  - per-service `is_running` False/True/False + start-twice-is-a-no-op
    (parameterized over all four services);
  - stop-without-start safe.
  All 4 pass against the pre-refactor code.
- Step 3: created `ralphman/threaded_service.py` (`ThreadedService`,
  ~130 lines incl. docstrings). Hooks: `_work_once()` (abstract),
  `_on_starting()` (watch dispatcher replay), `_on_stopped()` (exporter
  final flush), `abandon_log` label (None disables the abandonment log,
  matching log_exporter's current behavior).
- Step 4 (partial): migrated `chat_consumer.py` to subclass
  `ThreadedService`. Tests green: test_threaded_service_lifecycle,
  test_consumer_shutdown_paths, test_consumer_shutdown_pipeline,
  test_chat_classifier, test_module_split.

## Iteration 2 (done)

- Migrated `pipeline_consumer.py` to subclass `ThreadedService`
  (name `ralphman-pipeline-consumer`, `abandon_log="pipeline consumer"`,
  `_work_once` -> `consume_once`). Deleted the duplicated
  `is_running`/`start`/`stop`/`_run` and the now-unused `threading`
  import. Fixed a duplicated `__init__` header introduced mid-edit.
- Base-class tweak: `stop(self, timeout: float | None = None)` typing
  (behavior unchanged; per-service defaults preserved via the
  `abandon_log`/`poll_interval` constructor args).
- Tests green: test_threaded_service_lifecycle, test_consumer_shutdown_pipeline,
  test_consumer_shutdown_paths, test_shutdown_drain, test_module_split
  (10 + 5 + 14 tests, all OK).

## Iteration 3 (done)

- Migrated `log_exporter.py` to subclass `ThreadedService`
  (name `ralphman-log-exporter`, no `abandon_log` — the exporter never
  logged abandonment; `_work_once` -> `flush_once`; `_on_stopped` hook
  carries the final flush with its exception-swallowing). Deleted the
  duplicated `is_running`/`start`/`stop`/`_run` and the now-unused
  `threading` import; added the dual-path `ThreadedService` import
  (same pattern as chat_consumer).
- Tests green: test_log_exporter + test_threaded_service_lifecycle
  (22 tests), test_shutdown_drain + shutdown paths (11 tests),
  test_module_split (14 tests), full suite
  `python run_tests.py --python-only` (1829 tests, 0 failures).
- `python dup_lint.py`: the `start()`/`stop()`/`_run()`/`is_running`
  groups shrank as expected — remaining hits are only
  `threaded_service.py` (the base) + `watch_dispatcher/core.py`
  (not yet migrated) + `scheduler.py`'s `is_running` (intentionally
  excluded) + unrelated JS fixtures.

## Iteration 4 (done)

- Migrated `watch_dispatcher/core.py` (last service). The previous
  iteration had removed the duplicated lifecycle methods but never
  added `ThreadedService` to the class bases — fixed:
  `class WatchDispatcher(ThreadedService, EvaluationMixin, DeliveryMixin)`.
  Restored the `STOP_GRACE_TIMEOUT` import and kept the public
  `stop(timeout=STOP_GRACE_TIMEOUT)` signature as a thin delegation to
  the base. `_work_once` -> `consume_once`; `_on_starting` carries the
  goal 33 delivery replay (best-effort, under the lock).
- Verification (all green):
  - `python run_tests.py --python-only`: 1829 tests, 0 failures.
  - Shutdown family: test_watch_dispatcher + lifecycle (15),
    test_shutdown_drain + shutdown paths + pipeline + log_exporter
    (31), test_module_split (14) — all OK.
  - `python dup_lint.py`: the `start()`/`stop()`/`_run()` duplication
    groups are GONE. Remaining `is_running` group is only
    `threaded_service.py` (base) + `scheduler.py` +
    `coordinator/core.py` (both intentionally excluded — the
    coordinator is a different service shape, not in this goal's
    scope). The four one-line `_work_once` delegations remain (that
    is the intended hook pattern, not duplication).

## Done — goal complete

All four services (chat_consumer, pipeline_consumer, log_exporter,
watch_dispatcher) subclass `ralphman/threaded_service.py`.
`scheduler.py` intentionally excluded (card-pick/run/apply lifecycle,
no abandonment log, cancels in-flight worker on stop).

## Stuck

- Iteration: 4
- Identical results: 4
- Do not retry unchanged. Change approach or declare the blocker.

Command:

```text
python - <<'EOF'
import ralphman.threaded_service as ts
import ralphman.watch_dispatcher.core as c
print(ts.ThreadedService, c.ThreadedService)
print(ts.ThreadedService is c.ThreadedService)
EOF
```

Last result:

```text
exit_code: 0
output:
MISSING
MISSING
```

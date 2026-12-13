# Progress — Goal 31: Health publishing for the log exporter

## Done

- `ralphman/log_exporter.py`:
  - `LogExporter.__init__` accepts `health_bus` and passes it to the
    shared `ThreadedService` base (which already publishes a heartbeat
    after every work pass — goal 28's shared-base decision).
  - Added the per-subsystem `_health_data()` hook publishing:
    `cursor` (lowest `exported.last_seq` across goal dbs), `latest_seq`
    (highest `MAX(seq)` across goal dbs), `lag` (latest − cursor,
    clamped ≥ 0), `last_processed_seq` (highest high-water mark after
    a pass that exported), `exported_count` (per-pass count).
  - Health lookups are best-effort: failures log at debug and degrade
    to `None` fields; publishing never changes flush behavior.
- `ralphman/scheduler_service/services.py`: `get_log_exporter()` now
  builds the health aggregator lazily and wires `paths.health_bus`
  into the exporter (same pattern as the other three consumers).
- New test module `ralphman/tests/test_log_exporter_health.py` (9
  tests): heartbeat keys on a work pass, empty pass, no-goal-db pass,
  lag with a backlog, lag with a failing goal db, degraded error
  detail, no-bus no-op, broken bus never breaks the pass, broken store
  degrades to `None` fields. Fakes injected at every boundary
  (`_FakeStore`, `_RecordingBus`, real goal dbs in a tempdir).

## Verification

- `python -m unittest ralphman.tests.test_log_exporter_health
  ralphman.tests.test_log_exporter` — 27 tests OK.
- Full parallel suite: PASS (2226 tests). One earlier run showed a
  single failure in `test_consumer_shutdown_dispatcher` (timing-based
  drain test, unrelated to the exporter — it never touches
  `LogExporter`); the module passes in isolation and the full suite
  passed on two subsequent runs.

## Notes

- `log_exporter.py` is now 492 lines (limit 500). A mechanical split
  (e.g. extracting the config builder) would be the natural follow-up
  if it grows further.
- No docs describe health publishing yet; nothing to update.
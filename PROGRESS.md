# Progress — Goal 1: Sandbox `paths` in the consumer-watchdog tests

## Done

1. **Sandboxed `paths` in `WatchdogTestCase`** (`ralphman/tests/test_consumer_watchdog.py`):
   - Base class now inherits `PathsSnapshotMixin` (from `tests/paths_snapshot.py`),
     which snapshots every mutable `paths` attribute in `setUp` and restores it in
     `tearDown`.
   - `setUp` calls `paths.configure(root=<tmpdir>, data_dir=<tmpdir>/data,
     journal_mode="OFF")` so any lazily-resolved store (chat store, settings store,
     board store) and path constant lands in the temp dir.
   - The default event log is set on **both** `events_log` aliases: the top-level
     `events_log` module and the package-qualified `ralphman.events_log` twin
     (`_pkg_events_log = sys.modules.get("ralphman.events_log")`), matching the
     pattern in `coordinator_helpers.py`. Both are cleared in `tearDown`.
   - Added `sys.path.insert` for the tests dir so `paths_snapshot` imports.

2. **Verified the sweep can no longer reach production state**:
   - `run_stuck_chat_sweep()` resolves `paths.get_chat_store()`, which builds
     `ChatStore(paths.CHAT_DB_FILE)`; with `paths.configure()` into the temp dir,
     `CHAT_DB_FILE` is `<tmpdir>/data/chats.db` (verified with a targeted script:
     configured path starts with the temp dir, restore returns the production path).
   - The sweep's publish goes through the dual-import `ralphman.events_log`, whose
     default log is now the test's temp log — no publish can reach the real
     `ralphman/data/board.db`.
   - No test in the module asserts on stuck-chat state, so no seeding was needed.

3. **Tests run**:
   - `python -m unittest tests.test_consumer_watchdog` (from `ralphman/`): 8 tests, OK.
   - Full suite `python run_tests.py`: PASS — 164 modules, 2064 tests, 0 failures;
     JS: 19 files, 0 failed. No tests deleted, skipped, or weakened.

## Acceptance criteria status

- [x] `test_consumer_watchdog.py` sandboxes `paths` per test, restores in teardown.
- [x] No production `ralphman/data/` path reachable from any test in the module.
- [x] Default event log set on every `events_log` alias the module can bind.
- [x] Full suite green, test count unchanged (2064).
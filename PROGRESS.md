# Progress — Goal 14

## Done

1. **Deleted `ralphman/tests/test_data_dir_guardrail.py`** — the
   `DataDirGuardrailTest` tripwire (structurally incapable of catching
   cross-module leaks under the parallel runner) and the whole module.
2. **Moved the two meta-tests** into a new
   `ralphman/tests/test_paths_snapshot.py` (next to `paths_snapshot.py`,
   which it tests):
   - `PathsSnapshotCoverageTest` (2 tests) — PATH_ATTRS coverage +
     restore_paths round-trip.
   - `SandboxConfigureTest` (1 test) — bare `configure()` with
     sandboxed `APP_DIR` stays in the sandbox.
   All 3 pass in the new home (`python -m unittest
   ralphman.tests.test_paths_snapshot -v`).
3. **AGENTS.md** — added the invariant as standing guidance under
   "Test discipline": no test touches the real `ralphman/data/`; every
   publish-capable test base sets the default event log on every
   `events_log` module object (see `coordinator_helpers.py`); use the
   `paths_snapshot` helper and `journal_mode="OFF"` seam, never a bare
   `paths.configure()` without sandboxing `APP_DIR`; the parallel
   runner's per-module process isolation means the discipline must live
   in each test base, not one guard module.
4. **References** — verified no explicit references to the guardrail
   module in `run_tests.py`, `run_tests_parallel.py`, CI config, or
   docs (it was discovered by the `test_*.py` glob).

## Verification

- `python -m unittest ralphman.tests.test_paths_snapshot -v` — 3 tests OK.
- Full suite `python run_tests_parallel.py` — **PASS**, 161 modules,
  2029 tests, 0 failures. (One earlier run had a flaky
  `test_board_sse.test_card_channel_receives_polled_goal_db_events`
  timeout; it passes standalone and on re-run — unrelated timing flake.)

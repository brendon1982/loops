# Goal: Shared DB-template test harness, applied to the remaining churn-heavy suites

Goal 02 introduced the pre-migrated template-database pattern inside
`ralphman/tests/test_board.py` (build one migrated `board.db` per test
class, copy it per test, open with the test-only `journal_mode="OFF"`
seam). The same pattern is now duplicated in four classes in that file
and is needed by roughly eight more modules. Extract it into a shared
test harness and apply it where the per-test migration churn is worst.

## Context — the problem

The pattern already exists, copy-pasted in `test_board.py`
(`BoardStoreTest`, `LoopConfigSeedTest`, `BlockedCardsTest`,
`FeatureStoreTest`): identical `setUpClass` (build template with
`BoardStore(template_path, journal_mode="OFF")`) and `setUp`
(`mkdtemp` inside the class dir + `shutil.copyfile` + open the copy).

Modules with the same per-test fresh-database churn, by size:

1. **`tools/test_board_*.py` + `tools/test_feature_tools.py` — ~260
   tests, the biggest hidden win.** Every test in the shared
   `BoardToolTestCase` base (`tools/test_board_tools.py`) does
   `TemporaryDirectory` -> `get_board_store(board_path)` -> full
   `BoardStore.__init__` (migrations + FTS bootstrap + seed). This
   suite has never been profiled module-by-module.
2. **`ralphman/tests/test_scheduler.py` (19), `test_coordinator.py`
   (20), `test_log_exporter.py` (15)** — real `BoardStore` per test in
   `setUp`.
3. **`ralphman/tests/test_board_api.py` (37), `test_features_api.py`
   (33), `test_pipeline_api.py` (17), `test_board_sse.py` (10)** —
   stores are built per test through `paths.configure()` /
   `paths.get_board_store()`; applying the template needs a small seam
   (e.g. pre-place a template `board.db` before first access, or a
   paths-level hook).
4. **`ralphman/tests/test_chats.py` (38)** — `ChatStore` per test; the
   catalogue migration is cheaper (no FTS) but the same idea applies
   and the `journal_mode` seam already exists in `chats.py`.
5. **`ralphman/loop/tests/test_progress_store.py` (19)** — same
   pattern; check and apply if it pays.

Explicitly NOT templated: `test_migrations.py` /
`test_board_migrations.py` (they test migrations from scratch — a
template would defeat the purpose), and modules with no DB churn
(`test_settings.py`, `test_events.py`, `test_module_split.py`).

## What to build

1. **A shared harness module** (e.g. `ralphman/tests/db_template.py`,
   or under `tools/` if the board-tool tests must use it — see
   constraints) providing a mixin or helper that encapsulates:
   - class-level template construction (one migration run per class);
   - per-test isolated copy into a fresh subdirectory of the class
     temp dir;
   - opening the copy with the test-only `journal_mode` seam;
   - class-level and per-test cleanup.
   Refactor the four `test_board.py` classes onto it as the first
   consumers (behaviour must not change).
2. **Apply it to the modules listed above**, biggest first. For the
   `paths`-based API modules, add the smallest seam that lets a
   pre-migrated template be placed before first store access; do not
   restructure `paths`.
3. **Measure before and after per module** (pattern:
   `investigations/time_ralphman_modules.py`; extend or add a
   variant for the `tools` suite) and record the numbers in
   PROGRESS.md. Profile the `tools` board-tool suite first — it has
   never been measured.

## Constraints

- **The `journal_mode="OFF"` seam stays test-only.** Production paths
  must keep WAL + synchronous=NORMAL exactly as today; the harness
  defaults to the seam but production code never sees it.
- **No shared mutable state across tests.** The harness must not hold
  state that leaks between tests within a module, and must not depend
  on test execution order. The parallel runner (goal 01) shards by
  module across processes, so a shared helper module is fine — each
  worker process imports it independently — but in-process isolation
  rules still apply.
- **`tools/` import discipline**: the board-tool tests import
  `ralphman.board` defensively (`tools/board_support.get_board_store`
  degrades to an error string when the import fails). A harness living
  in `tools/` must not hard-depend on `ralphman` at import time.
- **No assertion changes** in any touched test module; isolation of
  board/chat data between tests must be preserved.
- Do not template the goal databases unless goal 02's PROGRESS.md
  notes show `create_card`'s eager goal-DB migration is still a
  measurable cost and a clean seam exists; that is a deeper `board.py`
  change and out of scope by default.

## Tests

- The harness itself needs unit tests: template built once per class,
  each test gets an isolated copy, cleanup removes everything, and the
  seam never reaches production defaults.
- All tests in every touched module must pass unchanged.

## Acceptance criteria

- The duplicated template blocks in `test_board.py` are replaced by
  the shared harness.
- The harness is applied to the `tools` board-tool suite and at least
  the scheduler/coordinator/log-exporter modules; the `paths`-based
  API modules are converted or explicitly deferred with a reason in
  PROGRESS.md.
- PROGRESS.md records before/after per-module timings, including the
  first-ever profile of the `tools` board-tool suite.
- All touched suites pass; production behaviour is unchanged.

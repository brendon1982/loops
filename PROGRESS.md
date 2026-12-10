# Progress — Goal 05: shared DB-template test harness

## Iteration 9 — progress-store converted; final verification; committed

### What was done
- **Added the `journal_mode` seam to `ProgressStore.__init__`**
  (`ralphman/loop/progress_store.py`): one keyword parameter
  (`journal_mode: str = None`) forwarded to `_migrations.connect`, which
  already accepts the test-only seam (default `None` = production WAL).
  The only production call site (`scheduler_service.py`) passes no
  keyword, so production behaviour is byte-for-byte unchanged.
- **Added `GoalTemplateMixin` to `ralphman/tests/db_template.py`**:
  class-level goal-DB template via `ProgressStore(template, journal_mode=...)`,
  per-test copy into a subdir of the class temp dir (`self.db_path`),
  class/test cleanup. No long-lived store to close (ProgressStore
  connects per read/write). Also made `db_template.py` self-sufficient
  on `sys.path` (it inserts its own directory, `ralphman/`, and
  `ralphman/migrations/` at import time) so consumers outside
  `ralphman/tests/` (the loop tests) can import it — this fixed the
  `ModuleNotFoundError: No module named 'board'` when imported from
  `ralphman/loop/tests/`.
- **Converted `ralphman/loop/tests/test_progress_store.py`** onto
  `GoalTemplateMixin`: `ProgressStoreTestBase` now inherits the mixin;
  `store()` opens `ProgressStore(self.db_path, journal_mode=self.template_journal_mode)`
  ("OFF"). The per-test `mkdtemp`/`rmtree` boilerplate is gone. No
  assertion changes. The concurrency test (4 threads x 10 appends over
  the copied DB) passes — the per-write connect discipline is
  unaffected by the template.
- **Final verification (all green):**
  - `ralphman.loop.tests.test_progress_store`: 19 tests OK (0.57–0.66s,
    was 0.93s baseline).
  - `ralphman.loop.tests` (engine/api/sinks): 37 tests OK.
  - All 11 touched ralphman modules in one run: **373 tests OK**.
  - All 9 tools suites in one run: **252 tests OK**.
  - `investigations/time_ralphman_modules.py`: TOTAL 25.11s (was 27.95
    at baseline; run-to-run noise ±1s).
  - `investigations/time_tools_modules.py`: TOTAL 10.05s (was 31.09 at
    baseline).

### Final state — goal complete
- Harness (`ralphman/tests/db_template.py` + `tools/db_template.py`) with
  21 unit tests; consumers: `test_board.py` (4 classes), the 9 tools
  board-tool modules, scheduler, coordinator, log-exporter, chats,
  progress-store, and the 4 `paths`-based API modules.
- Production behaviour unchanged: the `journal_mode` seam is a keyword
  defaulting to `None` (WAL + synchronous=NORMAL) that production call
  sites never pass.

## Iteration 8 — API modules converted; ralphman after-timings recorded

### What was done
- **Re-ran `investigations/time_ralphman_modules.py`** (after the
  iteration-7 conversions, before the API-module work):

  | module | before | after |
  |---|---|---|
  | test_coordinator | 5.27 | 4.37 |
  | test_board | 2.97 | 2.61 |
  | test_chats | 2.43 | 0.59 |
  | test_scheduler | 1.25 | 1.13 |
  | test_log_exporter | 1.93 | 0.88 |
  | test_db_template (new) | — | 0.28 |
  | TOTAL (23 modules) | 27.95 | 24.04 |

- **Added `PathsTemplateMixin` to `ralphman/tests/db_template.py`**:
  class-level board template + per-test copy, plus a
  `configure_paths(paths_module, root, data_dir)` helper that runs
  `paths.configure()` with `template_journal_mode` and then swaps
  `paths.board_store` for one opened over the template copy (the
  documented "tests may replace paths.board_store" contract; `paths`
  itself untouched). `template_journal_mode = None` keeps WAL.
- **Converted the four `paths`-based API modules** onto
  `PathsTemplateMixin` (each: mixin in the class bases, `super()`
  calls in setUp/setUpClass/tearDownClass, `paths.configure(...)`
  replaced by `self.configure_paths(paths, ...)`):
  - `test_board_api.py` (37 tests, OK, ~2.5s — was 2.35s baseline;
    the remaining time is per-test HTTP round-trips, not DB setup:
    instrumented setUp/configure_paths/tearDown total ~1s of the 2.5s,
    the rest is request latency),
  - `test_features_api.py` (33 tests, OK, ~1.6s — was 1.51s),
  - `test_pipeline_api.py` (17 tests, OK, ~1.1s — was 0.98s),
  - `test_board_sse.py` (10 tests, OK, ~1.5s — was 1.50s; keeps
    `template_journal_mode = None` since it configures without the
    seam today).
  No assertion changes; the `_orig` snapshot/restore and temp-dir
  cleanup in each module's tearDown are unchanged. The API modules' DB
  setup was never the dominant cost (their per-test time is HTTP
  request latency), so the wall-clock gains are small — but the
  per-test migration run is gone and the pattern is now uniform.

### Current state
- Done: harness + unit tests, `test_board.py` (4 classes), tools suite
  (9 modules), scheduler, coordinator, log-exporter, chats, and all
  four `paths`-based API modules.
- Not yet done: `ralphman/loop/tests/test_progress_store.py` (19 tests).
  Analysis this iteration: `ProgressStore.__init__` calls
  `_migrations.connect(db_path)` with no `journal_mode` argument, but
  `registry.connect` already accepts the test-only `journal_mode` seam
  (default `None` = production WAL). Converting the module needs a
  one-line seam addition to `ProgressStore.__init__` (e.g.
  `journal_mode: str = None` forwarded to `_migrations.connect`) plus a
  `GoalTemplateMixin`-style harness use; the concurrency test
  (`TestConcurrency`) opens fresh stores per thread over the same
  copied DB, which the template pattern supports. Alternatively defer
  with a reason (19 tests, ~0.3s total — smallest remaining win).
- Full touched-suite verification and the final commit are still
  pending.

### Next step for iteration 9
1. Convert `test_progress_store.py` (add the `journal_mode` seam to
   `ProgressStore.__init__`, template the goal DB per class) or defer
   it with a recorded reason.
2. Run the full touched-suite set once more (test_board, test_db_template,
   the 4 API modules, scheduler, coordinator, log-exporter, chats,
   progress-store if converted, plus the 9 tools suites) and record the
   final numbers.
3. Commit all workspace changes.

## Iteration 7 — tools suite green and measured; scheduler/coordinator/log-exporter/chats converted

### What was done
- **Fixed the iteration-6 docstring corruption** in the 9 tools test files:
  replaced the literal `\"` sequences with `"`. One over-correction in
  `tools/test_board_query.py` (a legitimate `replace("\\", "/")` became
  `replace("\", "/")`) was repaired by hand.
- **Fixed `tools/db_template.py`**: `BoardToolTemplateMixin.setUpClass`
  never called `super().setUpClass()`, so `ShellDetectionMixin.setUpClass`
  never ran and `self.shell` was missing (3 errors in
  `test_board_tools.RegistryDispatchTests`). Added the `super()` call.
- **All 9 tools suites pass** (test_board_tools 40, watch 26, query 32,
  link 30, search 28, insight 27, tag 22, comment 17, feature_tools 30).
- **After-timings for the tools suite** (`investigations/time_tools_modules.py`):

  | module | before | after |
  |---|---|---|
  | test_board_watch | 4.70 | 2.48 |
  | test_board_tools | 3.85 | 1.00 |
  | test_board_insight | 3.38 | 0.96 |
  | test_board_link | 3.86 | 0.81 |
  | test_board_query | 4.08 | 0.72 |
  | test_board_search | 3.65 | 0.71 |
  | test_feature_tools | 2.05 | 0.52 |
  | test_board_tag | 2.17 | 0.44 |
  | test_board_comment | 1.46 | 0.32 |
  | 9-module total | ~29.2 | ~8.0 |

  (Whole-suite TOTAL 31.09 -> 9.80 including the non-DB modules.)
- **Converted `test_scheduler.py`, `test_coordinator.py`,
  `test_log_exporter.py`** onto `BoardTemplateMixin` (removed per-test
  `mkdtemp`/`rmtree`/`BoardStore` setUp boilerplate; coordinator keeps
  `template_journal_mode = None` for WAL and calls `super().tearDown()`
  after `coordinator.stop()`). Needed the `sys.path.insert` of the tests
  dir before `from db_template import ...` (same pattern as
  `test_board.py`). All pass: scheduler 19 (1.08s, was 1.25),
  coordinator 20 (4.36s, was 5.27), log-exporter 15 (0.90s, was 1.93).
- **Converted `test_chats.py` `ChatStoreTest`** onto `ChatTemplateMixin`
  (38 tests, 0.57s, was 2.43). One test-only fix: in
  `test_messages_survive_a_new_store_instance` the reopened store now
  passes `journal_mode=self.template_journal_mode` — with the setUp
  store's cached catalogue connection still open, the default WAL switch
  fails with "database is locked" (exactly what the seam exists for).
  `JournalModeSeamTest` untouched.

### Current state
- Done: harness + unit tests, `test_board.py` (4 classes), tools suite
  (9 modules), scheduler, coordinator, log-exporter, chats.
- Not yet done: `ralphman/loop/tests/test_progress_store.py` (19 tests;
  note `ProgressStore.__init__` has no `journal_mode` seam — it calls
  `_migrations.connect(db_path)` without one, so templating needs either
  a small seam addition or deferral with a reason), and the `paths`-based
  API modules (`test_board_api`, `test_features_api`, `test_pipeline_api`,
  `test_board_sse`) via `configure_paths_with_template` (helper exists in
  `db_template.py`, untested against real consumers).
- After-timings for the ralphman modules not yet re-measured with
  `investigations/time_ralphman_modules.py`.

### Next step for iteration 8
1. Re-run `investigations/time_ralphman_modules.py` and record the
   after-timings for the converted modules (board, scheduler,
   coordinator, log-exporter, chats).
2. Convert the API modules with `configure_paths_with_template` (or
   defer with a reason), then decide on `test_progress_store.py`
   (add the seam to `ProgressStore.__init__` or defer).
3. Run the full touched-suite set once more, then commit.

## Iteration 6 — harness unit tests green; test_board.py refactored; tools suite mid-refactor

### What was done
- **Fixed `test_db_template.py`** (the iteration-3/4 blocker was actually a
  test-design bug, not an import problem): the test classes drove the mixin
  through consumer instances that had no test methods and never called the
  consumer's `setUpClass`. Rewrote them to construct consumer instances with
  a real `test_noop` method and call `setUp`/`tearDown`/`setUpClass`/
  `tearDownClass` explicitly; renamed the class-teardown tests to `test_zz_*`
  so they run last (they delete the shared class dir); fixed the journal-mode
  assertions to match the documented seam semantics (a non-WAL database
  reverts to `delete` once the last connection closes — same check as
  `JournalModeSeamTest` in `test_board.py`). **All 21 harness unit tests
  pass** (`python -m unittest ralphman.tests.test_db_template`).
- **Refactored the four `test_board.py` classes** (`BoardStoreTest`,
  `LoopConfigSeedTest`, `BlockedCardsTest`, `FeatureStoreTest`) onto
  `BoardTemplateMixin`; `LoopConfigSeedTest` overrides `open_store()` to
  return `None` (raw-DB inspection). **All 144 tests pass** (2.81s, was
  2.97s baseline).
- **tools suite conversion (in progress):**
  - `tools/board_support.get_board_store` gained an optional `journal_mode`
    keyword (test-only seam; default `None` keeps production behaviour).
  - New `tools/db_template.py`: `BoardToolTemplateMixin` (class-level
    template via `get_board_store`, per-test copy into a subdir of the class
    temp dir, `workspace`/`board_path`/`store` attributes, `journal_mode="OFF"`
    seam) + `ShellDetectionMixin` (shell/kind detected once per class).
    No hard `ralphman` import at module import time — the ralphman import
    happens lazily inside `setUpClass` via `get_board_store`.
  - Rewrote the 9 base classes (`BoardToolTestCase`, `WatchToolTestCase`,
    `QueryToolTestCase`, `LinkToolTestCase`, `SearchToolTestCase`,
    `InsightToolTestCase`, `TagToolTestCase`, `CommentToolTestCase`,
    `FeatureToolTestCase`) to inherit the mixins; removed their per-test
    `TemporaryDirectory` setUp/tearDown and the now-unused `tempfile` /
    `get_board_store` / `detect_test_shell` imports.

### Known issue (must fix first next iteration)
- The scripted rewrite of the 9 tools test files corrupted the base-class
  docstring: the regex replacement wrote literal `\"\"\"` (backslash-escaped
  quotes) instead of `"""`, so all 9 files currently fail with
  `SyntaxError: unexpected character after line continuation character` at
  the `\"\"\"Base case: a real BoardStore in a temp workspace.\"\"\"` line.
  Fix: replace the literal `\"\"\"` sequences with plain `"""` in each file
  (e.g. `src.replace('\\\\\"\\\\\"\\\\\"', '"""')` or a targeted edit per file),
  then run the tools suites.

### Next step for iteration 7
1. Fix the docstring corruption in the 9 `tools/test_board_*.py` /
   `tools/test_feature_tools.py` files; run each tools suite
   (`python -m unittest tools.test_board_tools` etc.) and fix fallout
   (watch for `BoardEventsTests` in `test_board_insight.py`, which calls
   `super().setUp()` — should still work with the mixin).
2. Measure after-timings for the tools suite with
   `investigations/time_tools_modules.py` and record them here.
3. Then convert scheduler/coordinator/log-exporter (coordinator keeps
   `template_journal_mode = None` for WAL), chats, progress-store, and the
   API modules via `configure_paths_with_template`.

## Iteration 3 — import bug reproduced and narrowed; no code changes

### What was done
- Reproduced the known `ModuleNotFoundError: No module named 'db_template'`
  from `python -m unittest ralphman.tests.test_db_template` (fails at
  line 23 of `test_db_template.py`, the `from db_template import ...`).
- Verified the harness module itself imports cleanly: with
  `ralphman/tests/`, `ralphman/`, and `ralphman/migrations/` on
  `sys.path`, `import db_template` succeeds (exit 0, prints ok).
- Conclusion: the failure is specific to the unittest loader path —
  when the test module is imported as `ralphman.tests.test_db_template`,
  the `sys.path.insert` lines at the top of the file do not make
  `db_template` importable, even though the identical pattern works in
  `test_board.py` (`from board import ...`, 144 tests pass). The
  difference to investigate is how the two modules are loaded/ordered
  (e.g. `ralphman.tests` package import machinery vs. direct script
  execution, or a stale `__pycache__` for `db_template`).

### Current state
- `ralphman/tests/db_template.py` and `ralphman/tests/test_db_template.py`
  exist as written in iteration 2; no consumer refactors done yet.
- `test_db_template.py` still fails to import under
  `python -m unittest ralphman.tests.test_db_template`.

### Next step for iteration 4
1. Fix the import: run `python ralphman/tests/test_db_template.py`
   directly to confirm it works standalone; compare with how
   `test_board.py` is invoked; check for stale `__pycache__` in
   `ralphman/tests/`; if the package-import path is the problem, make
   the import robust (e.g. compute the tests dir from `__file__` and
   insert it before the `from db_template import`, or import via
   `from ralphman.tests import db_template` fallback).
2. Then proceed with the iteration-2 plan: refactor the four
   `test_board.py` classes onto `BoardTemplateMixin`, verify
   `test_board.py` passes, then apply to the tools suite,
   scheduler/coordinator/log-exporter, chats, progress-store, and API
   modules as time allows.

## Iteration 2 — baselines measured, harness module + unit tests written

### Baseline timings (recorded this iteration)

`investigations/time_ralphman_modules.py` (ralphman/tests, in-process):

| module | seconds |
|---|---|
| test_coordinator | 5.27 |
| test_board | 2.97 |
| test_chats | 2.43 |
| test_board_api | 2.35 |
| test_log_exporter | 1.93 |
| test_features_api | 1.51 |
| test_board_sse | 1.50 |
| test_scheduler | 1.25 |
| test_pipeline_api | 0.98 |
| TOTAL (all 22 modules) | 27.95 |

First-ever profile of the tools suite — new script
`investigations/time_tools_modules.py`:

| module | seconds |
|---|---|
| test_board_watch | 4.70 |
| test_board_query | 4.08 |
| test_board_link | 3.86 |
| test_board_tools | 3.85 |
| test_board_search | 3.65 |
| test_board_insight | 3.38 |
| test_board_tag | 2.17 |
| test_feature_tools | 2.05 |
| test_board_comment | 1.46 |
| TOTAL (all 14 modules) | 31.09 |

The 9 board-tool DB modules total ~29.2s — the biggest win, as
predicted. All 8 base classes share an identical setUp
(`TemporaryDirectory` + `get_board_store(board_path, workspace)`);
`test_board_insight.BoardEventsTests` overrides setUp but calls
`super().setUp()` first, so a mixin swap is safe everywhere.

### Files created
- `ralphman/tests/db_template.py` — the shared harness:
  - `BoardTemplateMixin` (class-level template via `BoardStore`,
    per-test isolated copy into a subdir of the class temp dir,
    `open_store()` hook — override or return None to skip opening,
    `template_journal_mode` class attr: `"OFF"` default, `None` for
    WAL-keeping modules like test_coordinator),
  - `ChatTemplateMixin` (same for `ChatStore`; tearDown closes the
    store then removes the dir),
  - `configure_paths_with_template(paths_module, tmpdir, data_dir,
    journal_mode, template_path)` — runs `paths.configure()` as-is,
    then replaces `paths.board_store` with one opened over a template
    copy (uses the documented "tests may replace paths.board_store
    directly" contract; no `paths` restructure).
- `ralphman/tests/test_db_template.py` — harness unit tests: template
  built once per class, isolated copies (fresh instance sees empty
  store), template never modified by a test, no-store variant, cleanup
  removes test dir and class dir, seam `"OFF"` yields journal_mode
  off / no -wal file, seam `None` yields WAL, and the paths helper
  (configure runs, store replaced and functional, default seam is
  `"OFF"`).

### Known issue (must fix first next iteration)
`python -m unittest ralphman.tests.test_db_template` fails with
`ModuleNotFoundError: No module named 'db_template'` raised at line 23
of the test module — i.e. the `sys.path.insert` lines above it did not
take effect for that import, even though the identical pattern works
in `test_board.py` (`from board import ...`, 144 tests pass). Manual
check: with `ralphman/`, `ralphman/tests/`, `ralphman/migrations/` all
on sys.path, `import db_template` succeeds. Next iteration: debug the
actual import order (e.g. run the test module directly with
`python ralphman/tests/test_db_template.py`, check for a stale
`__pycache__`, or compare how unittest resolves the two modules) and
fix it before refactoring consumers.

### Not yet done
- `test_board.py` four classes not yet refactored onto the mixin.
- tools suite, scheduler/coordinator/log-exporter, chats,
  progress-store, API modules not yet converted.
- No after-timings yet.

## Iteration 1 — reconnaissance (no code changes yet)

Explored the workspace; no files were modified except this PROGRESS.md.
Findings that shape the design:

### Existing pattern (goal 02)
- `ralphman/tests/test_board.py` has the copy-pasted template block in
  4 classes: `BoardStoreTest` (line ~38), `LoopConfigSeedTest` (~885),
  `BlockedCardsTest` (~1001), `FeatureStoreTest` (~1085). Each does
  `setUpClass` (mkdtemp class dir + `BoardStore(template, journal_mode="OFF")`)
  and `setUp` (mkdtemp subdir + `shutil.copyfile` + open copy).
  `LoopConfigSeedTest` copies the template but does NOT open a store in
  setUp (tests open stores themselves) — the harness must support that.
- `JournalModeSeamTest` (~1426) tests the seam itself; leave untouched.

### Key seams / facts verified
- `BoardStore.__init__(board_path, directory=None, loop_prompt=None,
  stop_hook=None, journal_mode=None)`; `directory` defaults to
  `<board dir>/goals`. `create_card` eagerly migrates a per-goal DB
  (`_migrate_goal_db`, honours `journal_mode`).
- `ChatStore.__init__(catalogue_path, directory=None, journal_mode=None)`;
  catalogue migrated eagerly at init; per-chat DBs migrated lazily on
  first connect; `close()` flushes and closes cached connections.
- `paths.configure(root, instance, data_dir, journal_mode)` builds
  `chat_store` and `board_store` eagerly (board store also seeds
  `loop_config` from the settings store). Handlers call
  `paths.get_board_store()` at request time, which honours a
  pre-set `paths.board_store` — so the API-module seam is: build the
  store from a template copy and assign `paths.board_store` directly
  (no `paths` restructure needed).
- `tools/board_support.get_board_store(board_path, workspace)` imports
  `ralphman.board` defensively and degrades to an `"error: ..."` string.
  A harness in `tools/` must not hard-depend on `ralphman` at import
  time (constraint).
- `tools/test_board_tools.py` `BoardToolTestCase` (base of 7 classes)
  and `tools/test_feature_tools.py` `FeatureToolTestCase` (base of 7
  classes) both do `TemporaryDirectory` + `get_board_store(...)` per
  test — the ~260-test churn target.
- `test_scheduler.py` `SchedulerTestBase` already uses `journal_mode="OFF"`
  per test. `test_coordinator.py` `CoordinatorTestBase` deliberately
  keeps WAL (concurrent access; documented in a NOTE comment — templating
  it must preserve WAL, i.e. template built with default journal mode).
  `test_log_exporter.py` `ExporterTestBase` uses default WAL too.
- API modules (`test_board_api.py`, `test_features_api.py`,
  `test_pipeline_api.py`, `test_board_sse.py`) already pass
  `journal_mode="OFF"` via `paths.configure()`; per-test cost is the
  full `BoardStore.__init__` + `ChatStore` build inside `configure()`.
- `test_chats.py` `ChatStoreTest` builds `ChatStore` per test (WAL
  default); `JournalModeSeamTest` in the same file must stay untouched.
- `ralphman/loop/tests/test_progress_store.py` `ProgressStoreTestBase`
  builds `ProgressStore(goal.db)` per test; `ProgressStore.__init__`
  runs `GOAL_SCHEMA.migrate` — a template of an empty goal DB applies.
- `ralphman/data/settings.json` has no `loopPrompt` key, so
  `default_settings()` supplies it; template seeding is deterministic.

### Planned design (not yet implemented)
- New shared module `ralphman/tests/db_template.py` with a mixin, e.g.
  `BoardTemplateMixin` (class-level template via `BoardStore`, per-test
  isolated copy into a subdir of the class temp dir, `journal_mode="OFF"`
  seam, class/test cleanup) plus a `ChatTemplateMixin` for `test_chats.py`.
- `tools/` variant (e.g. `tools/db_template.py` or a helper inside
  `tools/board_support.py`) that imports `ralphman.board` lazily inside
  the class-level setup only, never at module import time.
- API modules: pre-place a template copy at `BOARD_DB_FILE` (or assign
  `paths.board_store` after copying) before first access; keep
  `paths.configure()` otherwise as-is.
- Unit tests for the harness itself (template once per class, isolated
  copies, cleanup, seam never reaches production defaults).

## Next step for iteration 2
1. Write baseline timings: run `investigations/time_ralphman_modules.py`
   and add a variant timing the `tools` board-tool suite
   (`tools/test_board_tools.py`, `tools/test_feature_tools.py`) — the
   first-ever profile of that suite. Record numbers here.
2. Create `ralphman/tests/db_template.py` + its unit tests; refactor the
   four `test_board.py` classes onto it; verify `test_board.py` passes.
3. Then apply to `tools` suite, scheduler/log-exporter (and coordinator
   with WAL preserved), then chats/progress-store/API modules as time
   allows.

## Stuck

- Iteration: 4
- Identical results: 4
- Do not retry unchanged. Change approach or declare the blocker.

Command:

```text
cd /c/systems/loops && python -m unittest ralphman.tests.test_db_template -v 2>&1 | tail -25
```

Last result:

```text
exit_code: 0
output:
ok
```

## Stuck

- Iteration: 5
- Identical results: 4
- Do not retry unchanged. Change approach or declare the blocker.

Command:

```text
cd /c/systems/loops && python -m unittest ralphman.tests.test_db_template 2>&1 | tail -15
```

Last result:

```text
exit_code: 0
output:
test_y (__main__.D.test_y) ... has attr: False
C mro: (<class '__main__.C'>, <class 'db_template.BoardTemplateMixin'>, <class 'unittest.case.TestCase'>, <class 'object'>)
setUpClass: <bound method BoardTemplateMixin.setUpClass of <class '__main__.C'>>
D mro: (<class '__main__.D'>, <class 'unittest.case.TestCase'>, <class 'object'>)
D setUpClass: <bound method TestCase.setUpClass of <class '__main__.D'>>
ok

----------------------------------------------------------------------
Ran 1 test in 0.000s

OK
```

## Blocked

- Iteration: 5
- The same stuck command repeated across consecutive iterations.
- Stopped with `BLOCKED: repeated stuck pattern`.

Command:

```text
cd /c/systems/loops && python -m unittest ralphman.tests.test_db_template 2>&1 | tail -15
```

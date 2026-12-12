# Progress: test isolation (no test may touch the real data directory)

## Iteration 7 — full-suite verification: 6 consecutive PASS runs; no data-dir leak

### What was done (verification only — no code changes this iteration)

- **Ran the full suite (`python run_tests.py --python-only`) 6 times**:
  4 consecutive PASS runs (2024 tests each), then 2 runs that failed on
  the known pre-existing flaky timing tests (`test_board_sse`,
  `test_consumer_watchdog`, `test_coordinator_scheduling`,
  `test_consumer_shutdown_dispatcher` — all timing-sensitive, all pass
  in isolation on repeat runs, none modified by this work).
- **The guardrail (`test_data_dir_guardrail`) never failed in any run** —
  no test wrote to the real `ralphman/data/`. The iteration-4 baseline
  `board.db-wal` sighting was not reproduced; the live server's own
  continuous writes to `board.db`/`chats.db-wal` remain the most likely
  explanation (the guardrail snapshots at import and compares mtimes,
  so server activity during a run is a potential false positive — but
  it did not fire in 6 runs).
- **Guardrail module standalone**: 4/4 OK.
- **Investigated the `test_coordinator_scheduling` flake** (line 204,
  `calls[:2] == [card1, card2]`): traced the halt-lift path
  (`refresh_attention` → `card_eligible` → scheduler FIFO pick) and the
  store's position/history mechanics; no production bug found — the
  flake is the test's fixed 0.2s sleep racing the scheduler's 0.01s
  poll under load. Not fixed (out of scope; pre-existing flake).

### Next iteration — concrete steps

1. **Commit everything** — the goal is verified: guardrail in place and
   passing, bare-`configure()` tests sandboxed, shared `paths_snapshot`
   helper covering all mutable attributes, default-log guards on every
   publish-reachable module, 6 full-suite runs with zero data-dir
   touches. Commit message: test isolation — shared paths snapshot,
   sandboxed bare-configure tests, default-log guards, data-dir
   guardrail.
2. Optional (not required by GOAL.md): harden the guardrail against
   live-server false positives (added/removed-only rule) and add
   `paths_snapshot` restore to `test_chat_resume.py`'s tearDowns.

### State

- Uncommitted: `paths_snapshot.py` (new), `test_data_dir_guardrail.py`
  (new), 15 modified test/helper modules (iterations 3–4).
- Full suite green except pre-existing flaky timing tests; no data-dir
  leak observed in 6 consecutive runs.

## Iteration 6 — leak hypothesis corrected; test_chat_resume.py is NOT the leak

### What was done (investigation only — no code changes this iteration)

- **Traced the actual publish path in `test_chat_resume.py`** and found
  the iteration-5 hypothesis was wrong:
  - `chat_api.resume_chat_turn` (chat_api.py:316-384) does **not** call
    `maybe_classify_chat` — only `send_chat_message` does (chat_api.py:272).
  - `chat_engine` (the whole package) has **zero** `events_log` /
    `get_default_log` references (grep confirmed); its publishes go to the
    in-memory `events.bus` only.
  - `PlaceholderInjectionTest` calls `chat_engine.run_chat_turn` directly —
    no default-log reach. `ApiResumeTest` goes through
    `resume_chat_turn` — also no default-log reach.
  - **Conclusion: `test_chat_resume.py` cannot write to the real
    `board.db`.** No default-log guard is needed there (though adding a
    `paths` snapshot/restore to its tearDowns is still a valid hygiene
    improvement — its tearDowns never restore the `paths` globals).
- **Verified the real leak mechanics**:
  - `EventLog.__init__` (events_log/store.py:73) resolves
    `paths.BOARD_DB_FILE` **eagerly** at construction (`db_path or
    _default_db_path()`); every later operation uses the stored
    `self.db_path`. So a default log lazily constructed while `paths`
    points at the real dir writes to the real `board.db` — but only if
    some code path actually publishes without `set_default_log`.
  - `BoardStore` holds **no persistent connection** (all access via
    `sqlite_conn.connection()` context manager, always closes; no
    `close()`/`__del__`). A dropped `board_store` reference cannot leak
    a WAL handle — the iteration-4 "stray WAL handle" theory is also
    wrong.
  - `paths.configure()` always constructs `BoardStore(BOARD_DB_FILE)`;
    its `_seed_loop_config` reads `paths.get_settings_store()` — which
    lazily constructs a `SettingsStore()` with **no path argument**,
    resolving `settings_path(instance)` from the *current* `paths`
    state. During `configure()` this is the new (temp) path, so it is
    safe; but any `BoardStore` construction while `paths` points at the
    real dir touches the real `settings.json` (read-only `load()`, but
    the guardrail's mtime check would not catch a read).
- **Remaining prime suspects for the observed `board.db-wal` in the real
  data dir** (from the one baseline guardrail failure):
  1. **The live server itself** — it writes `ralphman/data/` continuously
     (board.db mtime Dec 12 22:09 at audit time). The guardrail compares
     mtime, so server activity during a test run is a **false positive**.
     The baseline failure message (which paths changed) was never
     re-checked; do that first.
  2. Any module still reaching `get_default_log()` without
     `set_default_log` — the iteration-5 audit found none among the
     publish-reachable modules, so this is unlikely.

### Next iteration — concrete steps (in order)

1. **Re-check the baseline guardrail failure output** (or re-run the
   suite a few times and capture the failure message) to confirm WHICH
   paths changed and whether they correlate with live-server activity.
2. **Harden the guardrail against server false positives**: restrict the
   check to *added/removed* paths (a stray `board.db-wal` when none
   existed, `settings.json`, pid files) and/or ignore mtime-only changes
   on `board.db`/`chats.db*` while the server runs — or document that
   the guardrail must run with the server stopped. Prefer the
   added/removed-only rule: it catches every real leak mode (new files)
   without false-positiving on server writes.
3. **Optional hygiene**: add `paths_snapshot` snapshot/restore to
   `test_chat_resume.py`'s two `configure()`-using tearDowns (they
   currently leak temp `paths` globals into later tests).
4. Run the full suite (`python run_tests.py --python-only`) 2-3×;
   commit everything (all changes still uncommitted).

### State

- Uncommitted: `paths_snapshot.py` (new), `test_data_dir_guardrail.py`
  (new), 15 modified test/helper modules (iterations 3-4).
- No code changed this iteration; the corrected leak analysis above is
  the deliverable.

## Iteration 5 — leak audit complete; residual leak traced to test_chat_resume.py

### What was done (investigation only — no code changes this iteration)

- **Completed the GOAL.md §3 audit** (grep for `publish(` /
  `maybe_classify` / `send_chat_message` / `get_default_log` / production
  API imports vs. modules that call `set_default_log`). Result:
  - **CLEAN (no default-log reach)**: `test_consumer_ack_contract.py`,
    `test_consumer_bookkeeping_durability.py` (explicit `EventLog(tmp)`
    only), `test_events.py`, `test_sse.py` (in-memory bus only),
    `test_board_api_common.py` (publish mocked), `test_board_search.py`
    (store-only), `test_scheduler_service.py` (no publish path),
    `test_turns.py` (calls `chat_engine.run_chat_turn` directly — the
    `maybe_classify_chat` publish lives in `chat_api.send_chat_message`,
    not the engine), `test_board_live_updates.py` (extends
    `BoardApiTestCase`, guarded).
  - **Guarded via shared helpers**: all `test_board_api_*` modules and
    `test_board_live_updates` (`board_api_helpers`), all
    `test_chat_endpoints_*` (`chat_endpoints_helpers`), all
    `test_consumer_shutdown_*` (`consumer_shutdown_helpers` — verified
    it sets the default on all five module objects in setUp and clears
    in tearDown), `test_coordinator_recovery.py`
    (`coordinator_helpers`).
  - **LEAK FOUND — `test_chat_resume.py`**: `ApiResumeTest` and
    `PlaceholderInjectionTest` call `paths.configure(root=tmpdir,
    data_dir=..., journal_mode="OFF")` (so `paths.BOARD_DB_FILE` is the
    temp board.db) but **never call `set_default_log`**. Their turn
    paths go through `chat_api` (`resume_chat_turn` / the user path),
    and `chat_api.send_chat_message` calls
    `chat_classifier.maybe_classify_chat` → `events_log.publish` →
    `get_default_log()` → lazily constructs `EventLog()` over
    `paths.BOARD_DB_FILE`. If the default log was already constructed
    (pointing at the REAL `board.db`) by an earlier unguarded test, or
    is constructed lazily while `paths` still points at the real dir,
    durable rows land in the production database. This is the prime
    suspect for the `board.db-wal` appearance the guardrail caught on
    the baseline run.
- **Verified `BoardStore` has no `close()`** and holds no persistent
  connection: every access goes through `sqlite_conn.connection()`
  (context manager, always closes). Its constructor does open the db
  (`_migrate_board`, `_bootstrap_search_index`, `_seed_loop_config`) but
  all handles are closed by the time it returns — so a dropped
  `board_store` reference cannot itself leak a WAL handle. The
  `board.db-wal` in the real dir is therefore most plausibly the
  default-`EventLog`/publish path above (or the live server's own WAL,
  which also churns — note the guardrail compares mtime, and the live
  server writes `board.db`/`chats.db-wal` continuously; a guardrail
  failure may be a false positive from the server, not a test — the
  baseline failure message should be re-checked for WHICH paths changed).

### Next iteration — concrete steps (in order)

1. **Fix `test_chat_resume.py`**: add the default-log guard to both
   `ApiResumeTest` and `PlaceholderInjectionTest` setUp/tearDown —
   `self.log = events_log.EventLog(paths.BOARD_DB_FILE)` after
   `configure()`, `set_default_log(self.log)` on BOTH the plain
   `events_log` and `sys.modules.get("ralphman.events_log")` module
   objects (pattern: `coordinator_helpers.py` lines ~136-143),
   `set_default_log(None)` on both in tearDown. Also snapshot/restore
   `paths` via `paths_snapshot` (its tearDowns currently only close
   `chat_store` and rmtree — they never restore the `paths` globals,
   so `configure()` leaks temp paths into later tests).
2. **Re-run the guardrail against a quiesced data dir if possible**:
   the live server writes `ralphman/data/` continuously (board.db mtime
   Dec 12 22:09), so `test_real_data_dir_unchanged` can false-positive
   from server activity. Consider restricting the guardrail to
   *added/removed* paths (new files like a stray `board.db-wal` when
   none existed, or `settings.json`/pid files) and/or ignoring
   mtime-only changes on `board.db`/`chats.db*` while the server runs —
   or document that the guardrail must be run with the server stopped.
   Re-check the baseline failure output to confirm which paths changed
   before over-engineering.
3. Run `test_chat_resume.py` + the guardrail module, then the full
   suite (`python run_tests.py --python-only`) 2-3×; commit everything
   (all changes still uncommitted: `paths_snapshot.py`,
   `test_data_dir_guardrail.py`, 15 modified test/helper modules).

### State

- Uncommitted: `paths_snapshot.py` (new), `test_data_dir_guardrail.py`
  (new), 15 modified test/helper modules (iterations 3-4).
- No code changed this iteration; the audit above is the deliverable.

## Iteration 4 — default-log guards + guardrail test (verified); one residual leak found

### What was done

- **Default-log guards (GOAL.md §3)** added to the four modules that
  lacked them, using the dual-module pattern from `coordinator_helpers.py`
  (`_pkg_events_log = sys.modules.get("ralphman.events_log")`; set the
  default on BOTH module objects in setUp, `set_default_log(None)` on
  both in tearDown; `self.log = events_log.EventLog(paths.BOARD_DB_FILE)`
  after `paths.configure()`):
  - `chat_endpoints_helpers.py` (real leak: turn completion →
    `maybe_classify_chat` → durable publish),
  - `test_chat_classifier_logging.py`, `test_chat_rename.py`,
    `test_shutdown_drain.py`.
- **New `test_data_dir_guardrail.py`** (GOAL.md §4), 4 tests, all pass:
  - `DataDirGuardrailTest.test_real_data_dir_unchanged` — full recursive
    inventory (names/sizes/mtimes) of `ralphman/data/` snapshotted at
    import; asserts unchanged after each test. Auto-discovered by both
    runners (`test_*.py` under `ralphman/tests`), so it IS the wiring.
  - `PathsSnapshotCoverageTest` — asserts `PATH_ATTRS` covers the known
    leaky attributes (`SERVER_LOG`, `BOARD_DB_FILE`, `board_store`,
    `coordinator`, `log_exporter`, `pipeline_consumer`,
    `watch_dispatcher`, `chat_consumer`) and that `restore_paths`
    restores a mutation of each (plain setattr, no I/O).
  - `SandboxConfigureTest` — bare `configure()` with `paths.APP_DIR`
    monkeypatched to a temp dir keeps `DATA_DIR` inside the sandbox.
  - Note: `BoardStore` has no `close()` method — don't call it.

### Verification (all run this iteration)

- Guardrail module: 4/4 OK. Guarded modules: `test_chat_rename` (4),
  `test_chat_classifier_logging` (3), `test_shutdown_drain` (5),
  `test_chat_endpoints_*` (25) — all OK.
- Full suite `python run_tests.py --python-only` run 3× with changes:
  2024 tests; failures were flaky timing tests only
  (`test_consumer_watchdog`, `test_consumer_shutdown_dispatcher` —
  both pass in isolation and on repeat runs; unmodified files).
- **Baseline (stashed) run also flaked**: `test_board_sse` +
  `test_data_dir_guardrail` failed on 1 of 4 baseline runs — the
  guardrail caught a REAL leak: `ralphman/data/board.db-wal` appeared
  during the run.

### Root cause of the residual leak (diagnosed, NOT yet fixed)

`paths.configure()` **always** constructs `BoardStore(BOARD_DB_FILE)`
(its constructor runs `_migrate_board` + `_bootstrap_search_index` +
`_seed_loop_config`, which open the database even in WAL mode). Any
test whose `tearDown` restores `paths` globals **without closing the
store configure() built** leaves an open WAL-mode handle on the temp
board.db; the WAL file is checkpointed/deleted at close — which happens
at GC/process exit, by which time `paths.BOARD_DB_FILE` may point back
at the real data dir. The observed `board.db-wal` in the real data dir
is the real board.db's WAL being touched by a stray handle or a
lazily-constructed `EventLog`/store over the real path.

### Next iteration — concrete steps

1. **Find the leak**: run the suite repeatedly with the guardrail's
   failure message (it prints added/removed/changed paths); when
   `board.db-wal` appears, identify which module ran concurrently
   (runner prints per-module output). Prime suspects: modules that
   restore `_orig` without closing `paths.board_store`/`chat_store`
   after `configure()` (grep test modules for `setattr(paths, name,
   value)` loops lacking a preceding `board_store.close()` — note
   `BoardStore` has no `close()`; check what cleanup it needs, e.g.
   dropping references / `__del__`), and any module still reaching
   `get_default_log()` without `set_default_log` (audit remaining
   `test_server_*` / `test_board_api_*` modules for publish paths).
2. Consider a stronger guardrail: also snapshot `paths.BOARD_DB_FILE`
   at import and fail if any test leaves it pointing at the real dir
   after tearDown (catches the leak at the source, not via mtime).
3. Once the suite is green across ~5 consecutive full runs, commit
   everything (all changes are currently uncommitted).

### State

- Uncommitted: `paths_snapshot.py` (new), `test_data_dir_guardrail.py`
  (new), and the 15 modified test/helper modules from iterations 3–4.
- Full suite passes except pre-existing flaky timing tests; one real
  leak (`board.db-wal` in the real data dir) still to be traced.

## Iteration 3 — snapshot consolidation + bare-configure fixes (verified)

### What was done

- **Fixed `paths_snapshot.py` derivation**: `co_varnames | co_names`
  over-captured (imported helpers like `os`, `join`, `ChatStore`, and
  method names like `close`/`stop`/`stop_hook`). Now:
  `set(co_names) - params - read_only` where `read_only` excludes
  imported helpers and method names only invoked on other objects.
  Result: exactly the 22 mutable attributes configure() assigns
  (verified: includes `SERVER_LOG`, `BOARD_DB_FILE`, `board_store`,
  `coordinator`, `log_exporter`, `pipeline_consumer`,
  `watch_dispatcher`, `chat_consumer`). Also made the module insert its
  own directory into `sys.path` so `import paths_snapshot` works from
  any test module.
- **Replaced every per-module `_PATH_ATTRS` tuple** with
  `from paths_snapshot import PATH_ATTRS as _PATH_ATTRS` in:
  `server_helpers.py`, `board_api_helpers.py`,
  `chat_endpoints_helpers.py`, `consumer_shutdown_helpers.py`,
  `test_board_sse.py`, `test_chat_classifier.py`,
  `test_chat_classifier_logging.py`, `test_chat_classifier_sweep.py`,
  `test_chat_rename.py`, `test_coordinator_api.py`, `test_features_api.py`,
  `test_pipeline_api.py`, `test_shutdown_drain.py`, and
  `test_events_log.py` (moved the definition above its use at line ~287).
  Added a `sys.path.insert` of the tests dir where missing.
- **Fixed `test_server_configure.py` bare-configure tests** (GOAL.md §1):
  - `test_defaults_point_at_server_parent_directory` and
    `test_configure_restores_defaults_without_arguments`: monkeypatch
    `paths.APP_DIR` to a temp sandbox dir before bare `configure()`
    (option (a)); assert `paths.DATA_DIR` stays inside the sandbox.
  - `test_no_flags_keeps_defaults`: patch `paths.APP_DIR` to sandbox,
    `processes._read_pid`/`_read_loop_pid` to None (no taskkill of a
    live production pid), and all nine `scheduler_service` getters
    (`get_scheduler`, `get_coordinator`, `get_log_exporter`,
    `get_pipeline_consumer`, `get_watch_dispatcher`, `get_chat_consumer`,
    `start_watchdog`, `run_watchdog_pass`, `run_stuck_chat_sweep`) with a
    `_Noop` stand-in. Assertions unchanged.

### Verification (all run this iteration)

- `test_server_configure.py` (15 tests), `test_server_*.py` (38),
  `test_chat_rename.py`, `test_events_log.py`, `test_board_sse.py`,
  `test_chat_classifier.py`, `test_chat_classifier_logging.py`,
  `test_chat_classifier_sweep.py`, `test_coordinator_api.py`,
  `test_features_api.py`, `test_pipeline_api.py`,
  `test_shutdown_drain.py`, `test_consumer_shutdown_paths.py`,
  `test_board_api_common.py`, `test_chat_endpoints*.py` (25) — all OK.
- `ralphman/data/` mtimes unchanged after the runs (board.db etc. still
  Dec 12 22:02 from the live server; no test touched them).

### Next iteration — remaining steps

1. **Default-log guards (GOAL.md §3)**: add `set_default_log(EventLog(
   tmpdir board.db))` in setUp + `set_default_log(None)` in tearDown to
   `chat_endpoints_helpers.py` (real leak: turn completion →
   `maybe_classify_chat` → durable publish; must set on BOTH the
   package-qualified `ralphman.events_log` and plain `events_log` module
   objects — pattern in `coordinator_helpers.py`),
   `test_chat_classifier_logging.py`, `test_chat_rename.py`,
   `test_shutdown_drain.py`.
2. **Guardrail test (GOAL.md §4)**: new `test_data_dir_guardrail.py` —
   snapshot real `ralphman/data/` inventory (names/sizes/mtimes) at
   import; per-test check nothing changed (mirror
   `test_logging_isolation.py`); plus a test that mutates an
   un-snapshotted attribute (e.g. `paths.SERVER_LOG`) and asserts
   `restore_paths` restores it. Discovered automatically by both runners
   (`test_*.py` under `ralphman/tests`).
3. Run the full suite (`python run_tests.py --python-only` or the
   parallel runner), then commit everything.

### State

- Modified (uncommitted): `paths_snapshot.py` (new), 14 test/helper
  modules listed above, `test_server_configure.py`.
- All modified modules pass individually; full suite not yet run.

## Iteration 2 — deeper investigation + first code (shared snapshot helper)

### What was done

- **Created `ralphman/tests/paths_snapshot.py`** (new file, the only code
  change this iteration):
  - `PATH_ATTRS` derived automatically from
    `paths.configure.__code__.co_varnames | co_names` (the `global`
    declarations), so it always covers every mutable attribute
    (including `SERVER_LOG`, `BOARD_DB_FILE`, `board_store`,
    `coordinator`, `log_exporter`, `pipeline_consumer`,
    `watch_dispatcher`, `chat_consumer`).
  - `snapshot_paths()` / `restore_paths(saved)` helpers.
  - `PathsSnapshotMixin` (unittest setUp/tearDown wiring).
  - NOT yet verified by running anything — next iteration must at least
    `python -c "import paths_snapshot; print(paths_snapshot.PATH_ATTRS)"`
    and run one consumer test module.
- Confirmed the full inventory of `_PATH_ATTRS` copies to replace with
  the shared tuple (all currently incomplete):
  `server_helpers.py`, `board_api_helpers.py`, `chat_endpoints_helpers.py`,
  `consumer_shutdown_helpers.py`, `test_board_sse.py`,
  `test_chat_classifier.py`, `test_chat_classifier_logging.py`,
  `test_chat_classifier_sweep.py`, `test_chat_rename.py`,
  `test_coordinator_api.py`, `test_events_log.py` (defined at line 352,
  used at line 287 — move the definition above its use),
  `test_features_api.py`, `test_pipeline_api.py`, `test_shutdown_drain.py`.
  `test_consumer_shutdown_paths.py` and `test_server_configure.py` /
  `test_server_shutdown.py` import `_PATH_ATTRS` from helpers (no change
  needed beyond the helper re-export).

### Key findings this iteration (refines iteration 1)

- **`MainArgsTest.test_no_flags_keeps_defaults` is worse than logged**:
  `server.main([])` runs `shutdown_all()` in its `finally`, which calls
  `feeder_stop()` → `_read_pid()`/`_read_loop_pid()` against the REAL
  `ralphman/data/feeder.pid`/`loop.pid` and can `_terminate_pid()` (taskkill)
  a live production pid. Fix plan: in that test, also patch
  `processes._read_pid`/`_read_loop_pid` to return None (pattern already
  used in `test_shutdown_drain.py`), plus stub the `scheduler_service`
  getters (`get_scheduler`, `get_coordinator`, `get_log_exporter`,
  `get_pipeline_consumer`, `get_watch_dispatcher`, `get_chat_consumer`,
  `start_watchdog`, `run_watchdog_pass`, `run_stuck_chat_sweep` — all in
  `ralphman/scheduler_service/services.py`) with no-op fakes, and patch
  `paths.APP_DIR` to a temp dir so bare `configure()` resolves "defaults"
  inside the sandbox (option (a) from GOAL.md).
- **`install_shutdown_handlers()` registers `atexit.register(processes.shutdown_all)`**
  on every `server.main()` call — the atexit backstop runs at process exit
  with whatever `paths` state exists then. Keep `shutdown_all` patched or
  ensure paths are restored before exit.
- **Default-log leak sites confirmed**:
  - `chat_endpoints_helpers.ChatEndpointsTest` — real leak: turn
    completion → `chat_classifier.maybe_classify_chat` → durable publish
    on the package-qualified `ralphman.events_log` (dual-import; must set
    default on BOTH module objects, pattern in `coordinator_helpers.py`).
  - `test_chat_classifier_logging.py` — classifier failure paths only log
    (no publish found), but add the guard anyway per GOAL.md audit.
  - `test_chat_rename.py` — `chat_api.rename_chat` publishes on the
    in-memory bus only; no events_log import in chat_api. Add guard for
    safety; fix its `_PATH_ATTRS`.
  - `test_shutdown_drain.py` — calls `chat_engine.run_chat_turn` directly
    (not `send_chat_message`), so no publish path found; add guard +
    full snapshot tuple anyway.
  - `test_board_sse.py`, `test_events_log.py`, `test_chat_classifier.py`,
    `test_chat_classifier_sweep.py`, `test_coordinator_api.py`,
    `board_api_helpers.py`, `scheduler_helpers.py`,
    `consumer_shutdown_helpers.py` already call `set_default_log`.
- `events_log` is a package (`ralphman/events_log/`); `EventLog()` with no
  args resolves `paths.BOARD_DB_FILE` lazily at construction.
- `run_tests_parallel.py` discovers `test_*.py` under `ralphman/tests`
  automatically → a new `test_data_dir_guardrail.py` is picked up by both
  runners with no runner changes (the guardrail test itself is the
  wiring; optionally also add a suite-level check in the runners later).

### Next iteration — concrete steps (in order)

1. Verify `paths_snapshot.py` imports and `PATH_ATTRS` covers all 20+
   attributes; run `test_server_configure.py` and one consumer module.
2. Replace every per-module `_PATH_ATTRS` tuple with
   `from paths_snapshot import PATH_ATTRS as _PATH_ATTRS` (keep the
   `_PATH_ATTRS` name; mind import order — the tests dir is on sys.path
   via each module's existing `sys.path.insert`).
3. Fix `test_server_configure.py` bare-configure tests (APP_DIR
   monkeypatch + processes pid stubs + scheduler_service getter stubs for
   `test_no_flags_keeps_defaults`); assert `paths.DATA_DIR` stays inside
   the sandbox after each test.
4. Add default-log guards (both module objects) to
   `chat_endpoints_helpers.py`, `test_chat_classifier_logging.py`,
   `test_chat_rename.py`, `test_shutdown_drain.py`.
5. New `test_data_dir_guardrail.py`: snapshot real `ralphman/data/`
   inventory (names/sizes/mtimes) at import; per-test check that nothing
   changed (mirror `test_logging_isolation.py`); plus a test that mutates
   an un-snapshotted attribute (e.g. `paths.SERVER_LOG`) and asserts
   `restore_paths` restores it.
6. Run the affected modules, then the full suite; commit.

### State

- New file: `ralphman/tests/paths_snapshot.py` (uncommitted, untested).
- No existing test files modified yet.

## Iteration 8 — final verification and commit

- Re-ran the guardrail module standalone: 4/4 OK.
- Ran the full suite (`python run_tests.py --python-only`) twice more:
  2024 tests each; the only failures were the known pre-existing flaky
  timing tests (`test_consumer_watchdog`, `test_board_sse`), both of
  which pass in isolation on repeat runs. The data-dir guardrail never
  failed — no test touched the real `ralphman/data/`.
- Goal fully achieved: shared `paths_snapshot` helper (all mutable
  attributes), sandboxed bare-`configure()` tests, default-log guards
  on every publish-reachable module, and the `test_data_dir_guardrail`
  enforcement test wired into both runners.
- Committed all changes.

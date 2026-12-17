# Audit: TestPathsConfigureSandboxing regression and the ad-hoc fix in 8f8ecad

Date: 2026-12-17. Scope: investigation only — the audit found the fix
correct, so no corrective patch was needed.

## What broke, and when

- **Regressing commit: `33bbf44` ("Hard data-dir lock: one server per
  data directory, stale-lock takeover", 12-17 00:14 +04).** It introduced
  `tests/test_data_dir_lock.py` with
  `class TestPathsConfigureSandboxing(PathsSnapshotMixin):` — a plain
  mixin, not a `unittest.TestCase`. `PathsSnapshotMixin`
  (`ralphman/tests/paths_snapshot.py`, landed earlier in `13ba104`) is
  deliberately a plain class so it can be mixed into any base; on its own
  it provides no `addCleanup`, no `data_dir`/`_lock_path` helpers. Both
  tests in the class call `self.addCleanup(...)`, so they raise
  `AttributeError` at runtime — matching the observed failure. This was
  not a refactor that *dropped* an inheritance: no earlier version of
  the class existed (`git log --follow` shows only `33bbf44` and `8f8ecad`
  ever touched the file). The base was simply never there.
- **Fixing commit: `8f8ecad` (icon foundation, 12-17 11:50 +04).** It
  changed the declaration to
  `class TestPathsConfigureSandboxing(DataDirLockTestBase, PathsSnapshotMixin):`
  and added a `setUp` override that calls `super().setUp()` and re-points
  `self.data_dir` at `<tmp>/explicit` (a dir distinct from the base's
  `data_dir`, which matters for the override test — see below). The
  commit message discloses the fix and states no assertions changed; the
  diff confirms both.

## Verdict on the 8f8ecad fix: correct

- **MRO is right.** `(DataDirLockTestBase, PathsSnapshotMixin)` →
  unittest's `setUp` runs the mixin's snapshot *before* the base's
  `setUp` body (`_paths_saved` is captured first), and `tearDown`
  restores the snapshot *after* the base's cleanup machinery has run.
  The snapshot/restore contract in `PathsSnapshotMixin`'s docstring
  ("snapshot before the subclass body runs, restore after it") holds.
- **Semantics match the test names.**
  - `test_acquire_without_argument_uses_configured_data_dir`: calls
    `acquire_data_dir_lock()` with no argument; production code
    (`ralphman/data_dir_lock.py`, late `import paths; data_dir =
    paths.DATA_DIR`) resolves to the sandbox, and the test asserts the
    lock path is exactly `<sandbox>/server.lock` and the file exists.
  - `test_explicit_argument_overrides_paths_module`: configures the same
    sandbox, then acquires against the explicit `data_dir`; asserts the
    lock lands there **and** the configured dir got no lock file — the
    negative assertion is what proves the override.
- **AGENTS.md test discipline satisfied.**
  - paths_snapshot: uses the shared `PathsSnapshotMixin` (canonical
    helper), so every mutable `paths` global is restored in `tearDown`
    even though the tests call `paths.configure()` directly.
  - `journal_mode="OFF"` seam: passed to `configure()` as required.
  - No real data dir: `configure()` is sandboxed to a fresh
    `tempfile.mkdtemp`; both lock dirs are under the temp tree; the
    real `ralphman/data/` is never touched (also enforced by
    `tests/test_data_dir_guardrail.py`).
  - Network guard: module-level
    `from shared.network_guard import setUpModule, tearDownModule`.
- **Verified.** Full suite green: `python run_tests.py` (parallel
  runner, 219 modules, 2654 tests, plus 20 JS files) → VERDICT: PASS.
  Narrow module run also green under both raw unittest and the parallel
  runner (21 tests).

One cosmetic observation (not a defect, deliberately not changed):
`paths.configure(data_dir=...)` eagerly constructs `ChatStore`/
`SettingsStore` objects against the sandbox path. That is inherent to
the production `configure()` and the sandbox is temp-scoped, so no real
`ralphman/data/` access occurs.

## Why the regression survived to HEAD

The runner and the tree are **not** at fault — three independent checks:

1. **The pre-fix module passes 19/19 under the parallel runner.**
   Extracting `8f8ecad~1:tests/test_data_dir_lock.py` and running it via
   `python run_tests_parallel.py` gave `PASS 19 tests`. The mechanism:
   the runner invokes whole modules via `python -m unittest
   tests.test_data_dir_lock`, and unittest's `TestLoader` only treats a
   class as a test suite when it subclasses `TestCase`; a mixin-only
   class is silently skipped, so the module reports "Ran 19 tests, OK"
   with the broken class never collected. The `AttributeError` only
   surfaces under test-name selection: raw
   `python -m pytest tests/test_data_dir_lock.py` on the pre-fix file
   reproduces exactly the two reported failures (`2 failed, 19 passed`),
   and `python -m unittest <module>.TestPathsConfigureSandboxing`
   raises `TypeError: ... not a test`. Historical proof: the persisted
   run logs `.failed-test-runs/20261217T060436Z`, `...T064252Z`, and
   `...T072303Z` (all after the regression landed) each show
   `tests/test_data_dir_lock PASS 19 tests` — the suite was red-by-
   construction and the parallel runner could not see it.
2. **The "green" full-suite claims in the intervening commits were
   filtered runs, not full runs.** `8443892` (09:49) and `a45600e`
   (10:22) claim "full run_tests.py 3x / green"; their run folders
   (`20261217T055929Z`-`T060113Z`) show 225 modules / 2756-2772 tests,
   while every persisted run between 33bbf44 landing (04:01Z) and the
   fix (07:50Z) shows 216-219 modules / 2622-2696 tests — the counts
   only reconcile if those "full" runs used module filters (e.g.
   `-k shared`, `-k chat`) that excluded `tests/test_data_dir_lock`.
   There is **no persisted full-suite run** in that window: no run
   folder lists `test_data_dir_lock` as failed, and the module-count
   drop is inconsistent with an unfiltered run.
3. **The runner does capture run-time errors when a module runs** —
   nothing in `run_tests_parallel.py` (exit-code based, no `-x`, per-
   module captured output) masks a failure once the test actually
   executes. The mask is purely collection-level: unittest silently
   drops non-`TestCase` classes, and no repo-level guard asserts
   "collected test count == expected" per module, so a class that can
   never run is invisible to every full-suite run in the repo.

So the regression was caught by neither safety net: the runner's
per-module verdict trusted a class that never ran, and the commit
between the regression and the fix did not actually run the full suite.

## Recommendations (not applied; outside this goal's scope)

- Add a collection guard: a test (or runner check) that fails when a
  module's discovered test count drops or a test class fails to
  subclass `TestCase` — the mixin-not-a-TestCase footgun is now
  documented in `PathsSnapshotMixin` but unenforced.
- Treat "full suite" claims in commit messages as requiring the exact
  unfiltered invocation; a filtered run should say so (the runner's
  module count in the verdict block makes this auditable).
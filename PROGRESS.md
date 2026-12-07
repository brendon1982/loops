# Progress

## Iteration update: Clear PROGRESS.md before each new loop (this iteration)

New goal: "Before the feeder starts a new loop on a new goal markdown file,
it should clear the contents of the progress markdown file."

### Changes
* `ralph_feeder.py`:
  * New `PROGRESS_FILE` constant pointing at `PROGRESS.md` in the root.
  * New `clear_progress_file()` - truncates `PROGRESS.md` to empty (logs a
    warning instead of raising if the write fails).
  * `promote_goal_file()` now calls `clear_progress_file()` right after
    moving the goal file to `GOAL.md`, so every new loop starts with a
    clean progress file.

### Tests
* New `test_ralph_feeder.py` with 6 unit tests:
  * `clear_progress_file()` empties existing contents, creates the file
    when missing, and does not raise on write failure.
  * `promote_goal_file()` moves the goal and clears progress, clears
    progress before each of two consecutive loops, and leaves progress
    untouched when there is no goal file.

### Verification
* `python test_ralph_feeder.py` - **6 tests OK**.
* `python test_ralph.py` - 9 tests OK (no regressions).
* `node ralphman/tests/run-all.js` - 6/6 test files passed (no regressions).

## Iteration update: Multi-instance parameterization investigation (previous iteration)

New goal: "Investigate the work required to fully parameterize the loop
program with all of the files it uses so that in theory multiple loop
programs could be run at once."

Acceptance criterion met: investigation written to
`investigations/multi-instance-parameterization.md`.

### Findings
* `ralph.py` is **already fully parameterized**: `--workspace` controls every
  file it touches (`PROMPT.md`, `GOAL.md`, `PROGRESS.md`, `.ralph/<run-id>/`
  logs), and the `tools/` modules are workspace-scoped and path-confined.
  Run directories are microsecond-unique.
* Blockers to multiple concurrent instances are all in the surrounding
  layers: the feeder hard-codes its script directory as the root and never
  passes `--workspace`; singleton files (`ralphman/loop.pid`, `feeder.pid`,
  `feeder.log`, `settings.json`) would collide; `server.py` is single-root;
  the `goals/` queue is global.
* Recommended design: add `--workspace`/`--instance` to the feeder (pass
  `--workspace` through to `ralph.cmd`), instance-suffix the singleton files,
  and either run one RalphMan server per instance or make the server
  multi-root. Estimated ~100-200 lines of changes; no changes to `ralph.py`
  or the tools.

## Iteration update: Settings no longer overridden while editing (this iteration)

New goal: "Settings should not be overridden while they are being edited.
There is no need to poll on the settings screen; load the data when the user
navigates to it."

### Changes
* `ralphman/static/js/main.js`: removed the 10 s `setInterval` that called
  `settings.refresh()` while the settings view was active - this was the
  polling that overwrote in-progress edits. Settings are now loaded on boot
  and whenever the user navigates to the settings view (via the new nav
  `onShow` hook). To refresh, the user navigates away and back.
* `ralphman/static/js/nav.js`: `createNavModule` accepts an optional
  `onShow(view, previous)` callback invoked on every view switch; added
  `isActive(view)` helper. `current` starts as `null` so the initial
  `show()` reports its view.

### Tests
* `ralphman/tests/settings.test.js`: 2 new tests - "does not re-fetch
  settings while the settings view is shown" (no extra GETs, in-progress
  edit untouched) and "re-fetches settings when the user navigates back to
  the view".
* `ralphman/tests/nav.test.js`: 2 new tests - the `onShow` callback reports
  the shown view and previous view, and `isActive()` reflects the current
  view.

### Verification
* `node ralphman/tests/run-all.js` - **6/6 test files passed** (58 tests,
  including 4 new tests for this change).

## Iteration update: Settings screen implementation (previous iteration)

New goal: "Implement the Settings screen and loop settings flow file from
investigations." Both decisions from the investigation are implemented:

* **Decision 1 - settings changes while a loop is running apply to the
  next loop:** the feeder re-reads `ralphman/settings.json` before every
  loop it starts (`ralph_feeder.py :: load_loop_settings()` / `run_ralph_loop()`).
* **Decision 2 - hard-coded flags removed from the CMD file:** `ralph.cmd`
  is now just `python -u ralph.py %*` (and `ralph.sh` forwards `"$@"`);
  all flags come from `settings.py :: build_ralph_args()`.

Implementation (verified this iteration):
* `ralphman/settings.py` - defaults (the old `ralph.cmd` values),
  validation mirroring `ralph.py`'s `parse_args()`, atomic load/save of
  `settings.json`, and `build_ralph_args()` flag builder.
* `ralph_feeder.py` - reads settings before each loop and appends the
  built flags to the `ralph.cmd` / `ralph.sh` invocation.
* `ralphman/server.py` - `GET /api/settings` and `POST /api/settings`
  (validate + save; 400 on invalid input).
* UI - "Settings" side menu item, `#settings-view` form with Save/Reset,
  `static/js/settings.js` module, `api.settings()` / `api.saveSettings()`.

### Fixes this iteration
* `ralphman/tests/test_settings.py` had a broken `sys.path` insert (pointed
  at the tests dir instead of the `ralphman` dir), so the Python tests
  could not even import. Fixed; all 23 tests now pass.
* `ralphman/README.md` documented the Settings view, `settings.py`,
  `settings.js` and the new API endpoints.

### Verification
* `node ralphman/tests/run-all.js` - **6/6 test files passed** (54 tests,
  including 9 new settings-view tests).
* `python -m unittest ralphman.tests.test_settings -v` - **23 tests OK**.
* `python test_ralph.py` - 9 tests OK.
* `python -m py_compile ralphman/server.py ralphman/settings.py ralph_feeder.py` - OK.
* Live smoke test: started the server on port 8791; `GET /api/settings`
  returned the defaults, `POST` with `{"maxSteps": 300}` saved, and
  `{"maxSteps": 0}` was rejected with 400 "Max steps must be at least 1.".

## Iteration update: Settings investigation (previous iteration)

New goal: "Investigate how to improve RalphMan so that the settings
available for the loop program are exposed in a settings screen, and how
they can be flowed through when the feeder launches a loop."

Acceptance criterion met: investigation file written.

* Read `ralph.py` (full settings surface: CLI flags + `RALPH_*` env vars),
  `ralph_feeder.py` (launches `ralph.cmd` with no args), `ralph.cmd` /
  `ralph.sh` (hard-coded flags + `%*` / `"$@"` passthrough) and
  `ralphman/server.py` (feeder spawn, existing API patterns).
* Wrote `investigations/settings-screen-and-loop-settings-flow.md`
  covering: the complete settings inventory, the current launch chain,
  the recommended design (`ralphman/settings.json` + `/api/settings`
  GET/PUT + feeder flag passthrough + new "Settings" UI view following
  the Current Loop pattern), a testing plan, effort estimate and risks.
* Key finding: `ralph.cmd` appends `%*` after its hard-coded flags and
  argparse takes the last occurrence, so flags passed through the
  feeder chain already override defaults - no changes to `ralph.py`
  are needed.

## Iteration update: Current Loop view (previous iteration)

New goal: "Improve RalphMan. Add the ability to view the current loop."
Both acceptance criteria are implemented and verified.

### 1. New side menu item "Current Loop"
* `ralphman/static/index.html`: added a `data-view="current-loop"` button
  labelled "Current Loop" to the side nav, plus a new
  `#current-loop-view` section with a header (status + Refresh button) and a
  two-column body showing the Goal and Progress files.
* `ralphman/static/js/nav.js`: `VIEWS` now includes `"current-loop"`.
* `ralphman/static/js/main.js`: wires the new view into `el.views`, creates
  the `currentLoop` module, refreshes it on boot and every 10 s while the
  view is active.

### 2. Current Loop screen shows GOAL.md + PROGRESS.md with a refresh button
* `ralphman/server.py`: new `GET /api/current-loop` endpoint returning
  `{goal, progress, loopRunning}`; each file is read via `_read_text_file()`
  (name, size, content, missing flag, size-limit error handling).
* `ralphman/static/js/api.js`: `api.currentLoop()`.
* `ralphman/static/js/current-loop.js`: new module - renders both files,
  shows the loop running/stopped status, handles missing files and API
  errors, and re-fetches on the Refresh button click.
* `ralphman/static/css/layout.css`: `#current-loop-view` fills the view;
  `.current-loop-body` is a two-column grid with scrollable `<pre>` panes.

### Tests
* `ralphman/tests/current-loop.test.js`: 7 new tests - side menu item
  exists and is labelled "Current Loop", goal/progress contents render,
  loop status, refresh button re-fetches, missing-file placeholders, API
  error reporting, and nav switching to the current loop view.
* `ralphman/tests/load.js`: loads `current-loop.js` and exports
  `createCurrentLoopModule`.
* `ralphman/tests/nav.test.js`: view map updated for the new view.
* `ralphman/README.md`: documented the new view, module and API endpoint.

### Verification
* `node ralphman/tests/run-all.js` - **5/5 test files passed** (45 tests).
* `python -m py_compile ralphman/server.py` - OK.
* Live smoke test: started the server on port 8765 and fetched
  `/api/current-loop` - returned GOAL.md (299 bytes) and PROGRESS.md
  (12079 bytes) contents plus `loopRunning: true`.

## Next

None - goal achieved.

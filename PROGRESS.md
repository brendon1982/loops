# Progress

## Iteration update: Settings investigation (this iteration)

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

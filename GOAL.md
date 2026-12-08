# Goal: Remove the "Current Loop" feature from UI and server

## Summary

The "Current Loop" view (a nav tab showing GOAL.md / PROGRESS.md contents
plus loop running status) is being removed entirely. Delete the feature
from both the frontend (UI) and the backend (server), including its
tests. The feeder, loop settings, goals, chat, runs, logs, and events
features are **out of scope** — do not touch them.

## What the feature is today (inventory)

### Server (`ralphman/server.py`)

- `current_loop()` function (~line 410): returns `{"goal": ..., "progress": ..., "loopRunning": ...}`
  by reading `GOAL_FILE` / `PROGRESS_FILE` and calling `loop_running()`.
- Route handler: `if path == "/api/current-loop": return self._send_json(current_loop())` (~line 803).
- `GOAL_FILE` / `PROGRESS_FILE` globals (lines 84–85) are set in
  `configure()` (lines 126, 133–134) and are **only** used by
  `current_loop()` — remove them too, including from the `configure()`
  save/restore logic and the `_PATH_ATTRS`-style global lists.
- Check whether `_read_text_file()` has any other callers; if `current_loop()`
  is its only user, remove it as well. If other routes use it, keep it.
- Keep `loop_running()` and the loop-settings helpers — they belong to the
  feeder/settings features, not this one.

### UI (`ralphman/static/`)

- `js/current-loop.js` — delete the file.
- `css/current-loop.css` — delete the file.
- `partials/view-current-loop.html` — delete the file.
- `partials/nav.html` — remove the `<button data-view="current-loop">Current Loop</button>` nav item.
- `partials/head.html` — remove the `<link rel="stylesheet" href="css/current-loop.css">` line.
- `partials/foot.html` — remove the `<script src="js/current-loop.js"></script>` line.
- `index.html` — remove the `<!-- partial: view-current-loop.html -->` include comment/line.
- `js/api.js` — remove `currentLoop() { return api.request("GET", "/api/current-loop"); }` (line ~29).
- `js/main.js` — remove:
  - the `currentLoopGoal`, `currentLoopGoalTitle`, `currentLoopProgress`,
    `currentLoopProgressTitle`, `currentLoopStatus`, `currentLoopMessage`,
    `btnRefreshCurrentLoop` DOM lookups (lines ~46–52),
  - the `"current-loop": document.getElementById("current-loop-view")` entry
    in the views map (line ~74),
  - `createCurrentLoopModule(deps)` creation, `currentLoop.wire()`,
    `currentLoop.refresh()`, and the nav-change refresh branch
    `if (nav.active() === "current-loop") currentLoop.refresh();`
    (lines ~94, 115, 126, 136).
- `js/nav.js` — remove `"current-loop"` from the `VIEWS` array (line ~9).

### Tests

- `ralphman/tests/current-loop.test.js` — delete the file.
- `ralphman/tests/load.js` — remove `"current-loop.js"` from the script list (line ~60).
- `ralphman/tests/main.test.js` — remove the fake `/api/current-loop` fetch
  fixture (line ~41) and any assertions tied to it.
- `ralphman/tests/nav.test.js` — remove the `"current-loop": dom.getElementById("current-loop-view")`
  entry from the views map (line ~22).
- `ralphman/tests/settings.test.js` — same views-map entry (line ~284).
- `ralphman/tests/test_server.py` — remove `GOAL_FILE` / `PROGRESS_FILE`
  from the save/restore attribute list (line ~25) and the assertions at
  lines ~46–48 and ~61–63. Also remove any test that hits
  `/api/current-loop` if one exists.

## Work to do

1. Delete the three UI files (`js/current-loop.js`, `css/current-loop.css`,
   `partials/view-current-loop.html`) and `tests/current-loop.test.js`.
2. Strip all references listed above from partials, `index.html`,
   `api.js`, `main.js`, `nav.js`, and the JS tests.
3. Remove `current_loop()`, the `/api/current-loop` route, and the
   `GOAL_FILE` / `PROGRESS_FILE` globals + their `configure()` handling
   from `server.py`; update `test_server.py` accordingly.
4. Grep for leftovers and confirm zero hits:
   `grep -rn "current-loop\|currentLoop\|current_loop\|Current Loop" ralphman/ --exclude-dir=node_modules`
   (a mention in this goal file or docs is fine; code must be clean).
5. Run the full test suites:
   - Python: `python -m pytest ralphman/tests/ -x` (or the project's usual runner)
   - JS: `node ralphman/tests/run-all.js`
   All tests must pass.
6. Smoke-check the server: start it, load the UI, confirm the nav no longer
   shows "Current Loop", the remaining views (goals, chat, feeder,
   settings, logs) still work, and `/api/current-loop` returns 404.

## Acceptance criteria

- No references to the Current Loop feature remain in `ralphman/` code,
  partials, CSS, or tests.
- `/api/current-loop` no longer exists on the server.
- All Python and JS tests pass.
- The UI loads without console errors and all other views function normally.

## Out of scope

- Feeder feature, loop settings, `loop_running()`, goals view, chat,
  runs, logs, events — leave untouched.
- `GOAL.md` / `PROGRESS.md` files at the repo root — they stay; only the
  feature that displays them is removed.
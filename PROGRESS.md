# Progress

## Iteration (current)

### What was done
- Confirmed the root cause from the previous iteration: `ralphman/static/js/main.js`
  omitted `settingProgressSteps` from its `el` map, so `settings.js` threw
  `TypeError: Cannot set properties of null (setting 'value')` on the settings
  screen even though the server returned correct values.
- Added `ralphman/tests/main.test.js`, which boots the real `main.js` against
  the real `index.html` with a fake DOM/fetch. Before the fix it failed with
  `'' !== '5'` on `setting-progress-steps` (plus a static cross-check that
  flagged `settingProgressSteps` as unwired), reproducing the bug.
- Fixed `main.js` by adding
  `settingProgressSteps: document.getElementById("setting-progress-steps"),`
  to the `el` map.
- Extended `harness.js` `buildDom.querySelectorAll` to support simple
  descendant selectors (e.g. `"nav.side-nav button"`) so `main.js` can boot
  under the fake DOM; fixed a top-level recursion bug in that matcher found
  via the nav/settings tests.

### Verification
- `node ralphman/tests/main.test.js` → 3 passed, 0 failed.
- `node ralphman/tests/run-all.js` → 7/7 test files passed, 0 failures.

### Current state
- Goal achieved: unit test reproduces the bug, bug fixed, all tests pass.
- Changes committed to git.

### Next step
- None; goal complete. (Optional polish: add similar el-map cross-checks for
  the other modules in `main.test.js`.)
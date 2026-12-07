# Progress

## Goal
Settings screen threw a client-side error even though the server returned
correct values over HTTP.

## Diagnosis
The last update (commit d6d307b, "Dedicated end-of-iteration progress phase")
added a new `progressSteps` setting: new form field in `index.html`, new
render/collect/validate code in `settings.js`, and server support in
`settings.py`. But `main.js`'s `el` map was never updated with
`settingProgressSteps`, so `settings.js`'s `render()` hit
`el.settingProgressSteps.value = ...` on `null` and threw
"Cannot set properties of null" — a purely client-side error, matching the
report.

## Fix (commit b6d5290)
- `ralphman/static/js/main.js`: added
  `settingProgressSteps: document.getElementById("setting-progress-steps")`
  to the `el` map.

## Unit test that produces the bug (ralphman/tests/main.test.js)
Boots the real `main.js` against the real `index.html` with a fake fetch:
1. "boots without throwing and populates the settings form" — fails with
   the null-property error when the wiring is missing.
2. "every element id referenced by main.js exists in index.html".
3. "every el.* field used by settings.js is wired by main.js" — static
   cross-check that fails with `['settingProgressSteps']` when the wiring
   is removed.

## Verification (this iteration)
- Reproduced the bug: temporarily removed the `settingProgressSteps` line
  from `main.js`; `node tests/main.test.js` failed 2/3 tests with exactly
  the reported symptom. Restored the fix.
- Full JS suite: `node tests/run-all.js` → 7/7 files passed (64 tests).
- Python suite: `python -m unittest tests.test_settings` → 23 tests OK.

## Acceptance criteria
- [x] A unit test that produces this bug (main.test.js, verified by
      reintroducing the bug).
- [x] The bug has been fixed and the unit test passes.

Goal complete.
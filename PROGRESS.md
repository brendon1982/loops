# Progress

## Goal: machine-readable data-status on feeder/current-loop status elements

Status: COMPLETE

### Changes made

1. `ralphman/static/index.html`
   - Added `role="status"`, `aria-live="polite"`, and initial
     `data-status="stopped"` to `#feeder-status` and `#current-loop-status`.
2. `ralphman/static/js/feeder.js`
   - `refreshStatus()` now sets `el.feederStatus.dataset.status` to
     `"running"`/`"stopped"` alongside the text/class; sets `"unknown"` on
     fetch error.
3. `ralphman/static/js/current-loop.js`
   - `render()` now sets `el.currentLoopStatus.dataset.status` to
     `"running"`/`"stopped"` alongside the text/class.
4. `ralphman/static/css/components.css`
   - Added `.status[data-status="running"]` / `.status[data-status="stopped"]`
     selectors mirroring the existing `.running`/`.stopped` colors.
5. Tests
   - `ralphman/tests/feeder.test.js`: assert `dataset.status` in running and
     stopped tests; new test for `role="status"` / `aria-live="polite"` and
     initial `data-status`.
   - `ralphman/tests/current-loop.test.js`: assert `dataset.status` in the
     running test; new stopped-state test and ARIA live-region test.

### Verification

- `cd ralphman && node tests/run-all.js` → 9/9 test files passed, 0 failures
  (including the new data-status and ARIA assertions).
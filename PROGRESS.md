# Progress — Goal 38: Mark non-default settings values

## Done this iteration

- `ralphman/static/js/settings.js`:
  - Added `MODIFIED_FIELD_SPECS` mapping each form field to its settings
    key and comparison kind (text/number/bool).
  - Added `isFieldModified()` (trimmed string compare for text, numeric
    compare for numbers, boolean compare for the checkbox; no marking
    when `state.defaults` is not loaded yet).
  - Added `pipelineModified()`: compares the cleaned step list (same
    cleaning as `collect()`, so whitespace-only edits don't count)
    against `state.defaults.reviewPipeline`.
  - Added `markModified()`: toggles a `modified` class on each differing
    field and on `#pipeline-steps`, and shows/hides the new
    `#pipeline-modified-dot` span.
  - `render()` calls `markModified()` at the end; `wire()` attaches
    `input`/`change` listeners on the form (bubbling covers pipeline
    rows); `addStep`/`removeStep`/`moveStep` also call `markModified()`
    since those mutations fire no form events.
- `ralphman/static/partials/view-settings.html`: added
  `<span id="pipeline-modified-dot" class="modified-dot" hidden>` next
  to the Review pipeline label.
- `ralphman/static/css/forms.css`: `.modified` outline, `.modified +
  .hint::after` "• modified" suffix in warn colour, `.modified-dot`
  styling.
- `ralphman/tests/settings.test.js`: 6 new tests — unmarked when equal
  to defaults; marked on change; unmarked on revert; text/checkbox
  trimming; big textareas; pipeline section marker (add/remove); Reset
  leaves nothing marked.

## Verification

- `node ralphman/tests/run-all.js`: 55 passed, 0 failed (12/12 files).
- `python run_tests.py`: exit 0, all Python suites PASS, all JS suites
  pass.
- Manual smoke test (`smoke_settings.js`, a throwaway script in the
  workspace root): with settings.json (maxIterations 10, maxSteps 50)
  vs defaults 100/250, `setting-max-iterations` and `setting-max-steps`
  are marked. Note: the script fabricated the other defaults, so other
  fields whose real built-in defaults differ from settings.json also
  appeared marked — expected behaviour, not a bug.

## Final step (this iteration)

- Deleted the throwaway `smoke_settings.js` from the workspace root.
- Re-ran `node ralphman/tests/run-all.js`: 55 passed, 0 failed
  (12/12 files).
- Re-ran `python run_tests.py`: exit 0, all suites pass.
- Committed all changes.

Goal complete.

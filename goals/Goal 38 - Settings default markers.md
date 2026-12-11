# Goal 38: Mark non-default settings values

The settings page cannot tell the user which values differ from the
built-in defaults, so customised settings (e.g. maxIterations lowered
from 100 to 10) are invisible at a glance and the Reset button's
effect is hard to predict.

## Scope

1. `ralphman/static/js/settings.js` already keeps `state.defaults`
   (loaded on refresh from the API's `defaults` field). Use it:
   - After `render()`, compare each field's value against the default
     and mark fields whose value differs (e.g. a "modified" dot next
     to the label, or the default value shown greyed in the hint).
   - Re-evaluate on every input/change event so the marker tracks
     unsaved edits.
2. For text/number fields compare the trimmed string/number against
   the default; for the checkbox compare the boolean; for the big
   textareas (loop prompt, chat system prompt) compare the trimmed
   text.
3. The review pipeline editor: mark a step row as modified when it
   differs from the default pipeline (simplest acceptable version:
   mark the whole pipeline section when the step list differs from
   `state.defaults.reviewPipeline`).
4. Reset behaviour stays as-is (loads defaults into the form); the
   markers make it obvious which fields Reset will change.

## Explicitly out of scope

- Per-field "revert this field" buttons (nice-to-have, not required).
- Any server-side change — the API already returns `defaults`.
- Section grouping (Goal 36) and hints (Goal 37) — this goal only adds
  the modified marker; it must not depend on their markup details.

## Tests

- Update `ralphman/tests/settings.test.js`: a field whose value equals
  the default is unmarked; changing it marks it; reverting the edit
  unmarks it; Reset marks exactly the fields that changed.
- Manual smoke test: with the current settings.json (maxIterations 10,
  maxSteps 50 vs defaults 100/250), those two fields show as modified
  on load.
- Run the full suite (`python run_tests.py`) — all suites must pass.
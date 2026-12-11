# Goal: Adopt dom.js in the remaining view modules

The board now renders its lists through `dom.js`'s keyed
`renderList()`. The other views still hand-roll element construction
and full `innerHTML = ""` rebuilds: `chat.js` (sidebar list),
`runs.js` (run list, iteration list), `goals.js` (goal file list),
`settings.js` (pipeline steps). This goal migrates those list renders
to `dom.js` so the whole client follows one consistent shape — the
point being that agents writing new views copy the established pattern
instead of inventing a seventh style.

## What to build

1. **`chat.js` — sidebar list (`renderList`, ~line 313).** Migrate to
   `dom.js`'s `renderList()` keyed by chat id. Keep the existing
   two-line item layout and the active-chat highlighting.

2. **`runs.js` — run list (`renderRunList`) and iteration list
   (`renderIterationList`).** Migrate both to keyed `renderList()`
   (keyed by run id / iteration number). Keep the selection state
   behaviour (selecting a run renders its iterations; closing a run
   re-renders the list).

3. **`goals.js` — goal file list (`render`).** Migrate to keyed
   `renderList()` keyed by file name.

4. **`settings.js` — pipeline steps (`renderPipeline`).** Migrate to
   keyed `renderList()` keyed by step id/index. This view has add/remove
   step buttons, so the keyed reconcile must handle insertion and
   removal correctly.

5. **Explicitly out of scope — do not migrate these:**
   - The chat message thread (`renderMessages` in `chat.js`) and the
     board/goal event threads: these have seq-dedupe, stick-to-bottom
     scrolling, and expansion-state restoration where full rebuild on
     open/reconnect is the correct design.
   - `buildEventBubble` / non-collapsible event bubbles in `runs.js`.
   - Any form rendering (settings form fields, edit forms) — these are
     not lists and `h()` is not required for them; leave the existing
     `createElement` code unless a specific call site is trivially
     cleaner with `h()`.

6. **Tests.** Extend the existing per-module test files
   (`chat.test.js`, `runs.test.js`, `goals.test.js`, `settings.test.js`)
   with at least one identity-preservation assertion per migrated list
   (re-render keeps the same node objects for unchanged items) and one
   add/remove/reorder assertion. **You are explicitly allowed and
   expected to extend `harness.js`** if the fake DOM lacks a behaviour
   these tests need; keep harness changes minimal and in its existing
   style.

## Constraints

- No behaviour change for users: same lists, same labels, same
  selection/highlighting behaviour.
- Mechanical migration only — do not refactor surrounding logic, do
  not rename functions, do not restructure modules. If a call site
  fights the `renderList` contract, that is a signal to discuss in the
  goal's completion comment, not to redesign the contract mid-goal.
- The JS suite must pass, including the extended tests.

## Definition of done

- The four lists above render through `dom.js`'s `renderList()`; no
  `innerHTML = ""` remains in those render paths.
- Out-of-scope areas (message threads, event bubbles, forms) are
  untouched.
- New tests in the four module test files prove identity preservation
  and correct add/remove/reorder.
- Full test suite passes (`python run_tests.py`).

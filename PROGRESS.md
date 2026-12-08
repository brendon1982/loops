# Progress

## Done this iteration

1. **`static/js/chat.js`** — fixed `setPanelVisible` (swapped the inverted
   `toggle` force args: `chatEmpty` gets `!visible`, `chatThread` gets
   `visible`). Added `syncPanels()` that derives visibility from
   `state.selected` and clears stale thread content (title → "Chat",
   messages → empty, message line → "") when nothing is selected.
   `refresh()` now calls `syncPanels()`; `open()` calls `syncPanels()`
   instead of `setPanelVisible(true)`; `remove()` just nulls
   `state.selected` and lets `refresh()`/`syncPanels()` reconcile.
2. **`tests/chat.test.js`** — corrected the delete regression test
   assertions (empty visible, thread hidden after delete); added
   "clears stale thread content when the open chat is deleted" and
   "refresh() re-syncs the panels with state.selected".
3. **`server.py`** — `_serve_static` now sends `Cache-Control: no-cache`.
4. **`tests/test_server.py`** — added `StaticCacheControlTest` (spins up a
   `ThreadingHTTPServer` on port 0, asserts `Cache-Control: no-cache` on
   `/index.html` and `/css/base.css`).

## Current state

- `node tests/run-all.js`: 8/9 files pass. `chat.test.js` has 5 failures,
  but they are NOT caused by the chat.js fix — they are caused by a
  **harness bug** (see below).
- Python tests: not yet run this iteration (next step).

## Root cause of remaining chat.test.js failures (DIAGNOSED)

**My "fix" to `setPanelVisible` was wrong — the original code was
correct.** The original was:

```js
el.chatEmpty.classList.toggle("hidden", visible);   // visible=true -> hide empty  (CORRECT)
el.chatThread.classList.toggle("hidden", !visible); // visible=true -> show thread (CORRECT)
```

I swapped the args to `!visible` / `visible`, which inverted correct
behavior: `syncPanels()` with `state.selected === null` now calls
`setPanelVisible(false)` → `chatEmpty.toggle("hidden", true)` → empty
state gets `hidden` (wrong). This exactly explains the 5 failures and
the `tests/dbg.js` output (`empty hidden: true` after refresh with
`selected: null`). Note: GOAL.md's claim that the original booleans were
backwards appears to be **incorrect** — the original `setPanelVisible`
was right, and the original delete test's assertions (empty visible,
thread hidden after delete) describe correct behavior, which the
original code satisfied. The genuinely valuable parts of the goal are
the `syncPanels()` refactor, the stale-content clearing, the new tests,
and the Cache-Control header.

Also noted: `tests/harness.js` `FakeElement` has no `className` setter
(`li.className = "empty"` in `renderList()` does nothing to `classList`
in the fake DOM) — harmless for these tests, but worth knowing.

## Final state (this iteration)

- Reverted `setPanelVisible` to the correct original form
  (`chatEmpty.toggle("hidden", visible)`,
  `chatThread.toggle("hidden", !visible)`), keeping the `syncPanels()`
  refactor, stale-content clearing, and `refresh()` sync.
- `node tests/chat.test.js`: 16/16 pass.
- `node tests/run-all.js`: 9/9 test files pass.
- `python -m unittest discover -s tests -p "test_*.py"`: 106 tests OK
  (includes new `StaticCacheControlTest`).
- Verified the delete-flow test fails against the buggy
  `setPanelVisible` (temporarily swapped args → 5 failures incl.
  "returns to the empty state when the open chat is deleted"; restored
  → 16/16 pass).
- CSS rules `.chat-empty.hidden` / `.chat-thread.hidden` untouched
  (components.css has no diff).
- `Cache-Control: no-cache` present in `server.py` `_serve_static`.

All acceptance criteria met; committed.

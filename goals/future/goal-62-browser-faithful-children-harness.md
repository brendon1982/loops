# Goal 62: Browser-faithful `children` in the test harness (make the rename bug observable)

Depends on nothing. Goal 51 (the app-side fix) depends on this goal.

## The bug this goal makes observable

The app calls `element.children.find(...)` in 7 places
(`chat.js:413` in `updateListItemTitle`, and `board.js` lines 979, 994,
1058, 1069, 1081, 1084). In a real browser `children` is an
**HTMLCollection**: it has `length`, numeric index access, `item()`,
`namedItem()` and iteration — but **no `find`, `filter`, `map`,
`forEach`, `indexOf` or `slice`**. Every one of those 7 calls throws
`TypeError: ...children.find is not a function` in the browser.

Observed in production: a `chat_updated` rename event arrives at the
browser (confirmed via Chrome DevTools), the `chat.js` handler throws
inside the stream's dispatch try/catch (`events.js` logs
"event handler failed for chat_updated" to console and swallows it),
the list item never updates, and the stale title only corrects itself
on the next `refresh()` (switching chats/views).

The JS test harness never catches this because `FakeElement.children`
is a **plain array** (`ralphman/tests/harness.js:179`), which has
`.find()`. The harness diverges from the browser, so all tests pass
while the app is broken in production.

## What to build

1. **A browser-faithful `FakeHTMLCollection`** in
   `ralphman/tests/harness.js`:
   - Exposes ONLY the real HTMLCollection surface: `length`, numeric
     index access (`children[0]`), `item(i)`, `namedItem(name)`, and
     iteration (`for...of`, spread). A `Proxy` over an internal array
     is the cleanest implementation.
   - Deliberately does NOT expose `find`, `filter`, `map`, `forEach`,
     `indexOf`, `slice`, `push`, `splice` — calling them must throw
     `TypeError` exactly like the browser.
   - `FakeElement` keeps an internal `_children` array for mutation;
     the public `children` getter returns the collection view. All
     internal harness mutation sites (currently ~20: `push`, `splice`,
     `indexOf`, `children[i] =`, `children = []` in `appendChild`,
     `removeChild`, `insertBefore`, `innerHTML`, `textContent`,
     `_upgradeOnInsert`, the custom-element upgrade swap in
     `buildDom`, `parseFragment` paths, lines ~179-750) must be
     migrated to the internal array or helper methods.
   - The harness's own read sites (`textContent` getter's
     `children.map`, `querySelectorAll`/`find`/`findAll` walks,
     `nextSibling`, `firstChild`) keep working — they may use the
     internal array or `Array.from`.

2. **Migrate test-side usages**: 56 array-method calls on
   `.children` across the test files — `board.test.js` (19),
   `chat.test.js` (7), `runs.test.js` (1), `settings.test.js` (29).
   Wrap each with `Array.from(...)` (test code may use any API; only
   app code must be browser-faithful). `toHaveLength` assertions on
   `.children` keep working unchanged (the collection has `length`).

3. **Regression tests** (these are the observable failure):
   - `chat.test.js`: "chat_updated renames the list item without
     throwing in the browser DOM" — emit `chat_updated` with
     `console.error` captured (the real stream swallows handler
     exceptions and logs them, `events.js` dispatch), assert zero
     captured errors AND the list item title updated.
   - `board.test.js`: the existing "pipeline lifecycle events update
     the rendered rows in place" test already exercises the
     `board.js` `children.find` sites via direct `streamStub.emit`
     (no try/catch), so it will fail with the raw TypeError once the
     harness is faithful — verify that, and add the same
     console.error-capture style assertion for the
     `findStepTranscript` / history-placeholder sites (lines 979,
     994) if not already covered.

## Expected end state — DELIBERATELY RED

This goal ends with a failing JS suite, on purpose: the failures ARE
the deliverable (the observable bug). Expected failures, and only
these:

- `chat.test.js`: the new regression test fails (captured TypeError
  from `updateListItemTitle`), and any existing chat test that
  exercises `updateListItemTitle` fails the same way.
- `board.test.js`: "pipeline lifecycle events update the rendered
  rows in place" fails with
  `TypeError: ...children.find is not a function` (and any other test
  hitting the 6 `board.js` sites).

Everything else must be green: all other JS test files, and the full
Python suite (`python run_tests.py`) is untouched by this goal.

Record the exact failing test names and error messages in
PROGRESS.md so goal 63 can confirm it fixed precisely these.

## Constraints

- Do NOT change any app code (`ralphman/static/js/**`) in this goal —
  the app fix is goal 63. The red suite is the point.
- Do not weaken the harness to keep tests green (e.g. no
  `find`-shim on the collection).
- Keep the harness's existing style and comment discipline.

## Definition of done

- `FakeHTMLCollection` exposes only the real HTMLCollection surface;
  `children.find(...)` throws TypeError in the harness.
- All internal harness mutation/read sites migrated; no
  `this.children.push/splice/indexOf` remains.
- 56 test-side usages migrated to `Array.from(...)`.
- New regression tests added in `chat.test.js` (and board coverage
  verified/added).
- `node ralphman/tests/run-all.js`: every failure is a
  `children.find` TypeError in chat/board app code — nothing else.
- `python run_tests.py` fully green.
- PROGRESS.md lists the expected-red tests for goal 63.
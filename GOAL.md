# Goal 62: Browser-faithful `children` in the test harness (make the rename bug observable)

Depends on nothing (the board.js module split, goals 57-61, is done).
Goal 63 (the app-side fix) depends on this goal.

## The bug this goal makes observable

The app calls `element.children.find(...)` in 7 places. In a real
browser `children` is an **HTMLCollection**: it has `length`, numeric
index access, `item()`, `namedItem()` and iteration — but **no `find`,
`filter`, `map`, `forEach`, `indexOf` or `slice`**. Every one of those 7
calls throws `TypeError: ...children.find is not a function` in the
browser.

The 7 sites (verified against the post-split code — board.js was split
into board-helpers.js / board-goal-dialog.js / board-pipeline.js /
board-feature-dialog.js by goals 57-61; six of the seven sites now live
in `board-pipeline.js`):

1. `ralphman/static/js/chat.js:515` — `updateListItemTitle`:
   `el.chatList.children.find((c) => c.dataset.chatId === ...)`.
2. `ralphman/static/js/board-pipeline.js:326` — `findStepTranscript`:
   `step.children.find((c) => c.hasClass("board-pipeline-transcript"))`.
3. `ralphman/static/js/board-pipeline.js:341` — history-placeholder
   lookup in `appendPipelineEvent`:
   `container.children.find((c) => c.hasClass("board-history-empty"))`.
4. `ralphman/static/js/board-pipeline.js:406` — `updateRunLine`:
   `div.children.find((c) => c.hasClass("board-pipeline-run-line"))`.
5. `ralphman/static/js/board-pipeline.js:417` — `updateStepLine`:
   `div.children.find((c) => c.hasClass("board-pipeline-step-line"))`.
6. `ralphman/static/js/board-pipeline.js:429` — `updateProposalStatus`:
   `div.children.find((c) => c.hasClass("board-pipeline-proposal-status"))`.
7. `ralphman/static/js/board-pipeline.js:432` — `updateProposalStatus`:
   `!div.children.find((c) => c.hasClass("board-pipeline-proposal-open"))`.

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

Other `.children` uses in app code are already browser-valid and must
NOT be touched: `chat.js:311` (`div.children[0]` — numeric index),
`runs.js:161` (`for...of` — iteration), `board.js:259` and `dom.js`
(spread `[...children]`), and `.children.length` reads.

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
   - The harness's own read sites keep working — they may use the
     internal array or `Array.from`. Verified current sites:
     `textContent` getter's `children.map` (line ~249), `indexOf`
     calls in `insertBefore`/`removeChild`/`nextSibling`/`previousSibling`
     paths (lines ~326, 333, 342, 355, 465), the custom-element upgrade
     swap (line ~749), and the `querySelectorAll`/`find`/`findAll`
     walks.

2. **Migrate test-side usages**: 60 array-method calls on `.children`
   across the test files (verified counts post-split):
   `settings.test.js` (29), `board-pipeline.test.js` (9),
   `board-render.test.js` (9), `board-goal-dialog.test.js` (4),
   `board-feature-dialog.test.js` (3), `chat.test.js` (5),
   `runs.test.js` (1). Wrap each with `Array.from(...)` (test code may
   use any API; only app code must be browser-faithful).
   `toHaveLength` assertions on `.children` keep working unchanged
   (the collection has `length`).

3. **Regression tests** (these are the observable failure):
   - `chat.test.js`: "chat_updated renames the list item without
     throwing in the browser DOM" — the existing
     "chat_updated renames the list item title in place" test (line
     ~1343) exercises the site but does not capture console errors;
     add console.error capture (the real stream swallows handler
     exceptions and logs them, `events.js` dispatch) and assert zero
     captured errors AND the list item title updated.
   - `board-pipeline.test.js`: the existing "pipeline lifecycle events
     update the rendered rows in place" test (line ~207) already
     exercises the `board-pipeline.js` `children.find` sites via direct
     `streamStub.emit` (no try/catch), so it will fail with the raw
     TypeError once the harness is faithful — verify that, and add the
     same console.error-capture style assertion for the
     `findStepTranscript` / history-placeholder sites (lines 326, 341)
     if not already covered.

## Expected end state — DELIBERATELY RED

This goal ends with a failing JS suite, on purpose: the failures ARE
the deliverable (the observable bug). Expected failures, and only
these:

- `chat.test.js`: the new regression test fails (captured TypeError
  from `updateListItemTitle`), and any existing chat test that
  exercises `updateListItemTitle` fails the same way.
- `board-pipeline.test.js`: "pipeline lifecycle events update the
  rendered rows in place" fails with
  `TypeError: ...children.find is not a function` (and any other test
  hitting the 6 `board-pipeline.js` sites).

Everything else must be green: all other JS test files (15 files
currently pass), and the full Python suite (`python run_tests.py`) is
untouched by this goal.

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
  `this.children.push/splice/indexOf/map` remains.
- 60 test-side usages migrated to `Array.from(...)`.
- New regression tests added in `chat.test.js` (and board-pipeline
  coverage verified/added).
- `node ralphman/tests/run-all.js`: every failure is a
  `children.find` TypeError in chat/board-pipeline app code — nothing
  else.
- `python run_tests.py` fully green.
- PROGRESS.md lists the expected-red tests for goal 63.
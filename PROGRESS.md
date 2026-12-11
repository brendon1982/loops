# Progress

## Goal 42: Goal dialog "Goal" tab — implementation done, tests written but NOT yet run

### Done this iteration

- `ralphman/static/js/api.js`: added `cardTags`, `updateCardTags`,
  `cardLinks`, `cardComments`, `addCardComment` endpoint wrappers.
- `ralphman/static/partials/view-board.html`: goal dialog now has three
  tabs — **Goal** (default, active), Events, History — plus a
  `#goal-detail` section with six blocks: `#goal-detail-body`,
  `#goal-detail-progress`, `#goal-detail-prompt` (a `<details>`
  disclosure), `#goal-detail-tags`, `#goal-detail-links`,
  `#goal-detail-comments`. Events/History sections start hidden.
- `ralphman/static/js/board.js`:
  - Header comment block updated to describe the three-tab structure.
  - New el entries (`goalTabGoal`, `goalDetail*`) and state
    (`goalTab: "goal"`, `goalDetailCard/Tags/Links/Comments/Loaded`).
  - `setGoalTab` extended for "goal"; activating it lazily loads
    tags/links/comments via `loadGoalDetailExtras` (guarded by
    `goalDetailLoaded` + card id).
  - New module section rendering the six blocks: body (read-only, all
    columns), latest progress (+ empty state "No progress recorded
    yet."), collapsed prompt, tag chips (editable add/remove for
    backlog cards via the Goal 41 endpoints), link rows labelled
    "depends on"/"blocks"/"linked to" (click opens the linked goal via
    `openGoal`; dead links non-clickable), comment thread (oldest
    first) + add-comment box (any column; refetches thread after add).
  - `openGoal` now renders the Goal tab by default and resets the
    goal-detail state; `syncGoalDialog` clears it on close; `wire()`
    binds the new tab button.
- `ralphman/static/css/board.css`: styles for the new blocks
  (`.board-goal-*`: heading, body/progress/prompt text, empty state,
  tag chips + input, link rows, comment rows + add box), consistent
  with existing dialog styles.
- `ralphman/tests/board.test.js`: added `goalTabGoal`/`goalDetail*` to
  the test el map and 9 new tests covering: default Goal tab + body,
  progress record + empty state, collapsed prompt, lazy tags/links/
  comments load, backlog tag editing (add + remove), link-row click
  opening the linked goal, comment add + thread refresh, and Events/
  History tabs still working.

### This iteration (test run + fixes)

- Ran `node tests/board.test.js`: 71 passed, 1 failed. The failure was
  "adding a comment posts to the comments endpoint and refreshes the
  thread" — the harness `expect` has no `toBeLessThan` matcher.
- Fixed the test: added `const assert = require("assert")` to
  board.test.js and replaced the `toBeLessThan` call with
  `assert.ok(text.indexOf("First note.") < text.indexOf("Second note."), ...)`.
- Re-ran: still 71 passed, 1 failed — now the assertion itself fails,
  meaning the comment thread is NOT refreshing after the add (or the
  second comment is not rendering). The POST assertion
  (`postCalls` length 1, body `{ text: "Second note." }`) passes, so
  `addGoalComment` fires and posts correctly; the problem is in the
  refresh path (`loadGoalDetailComments` → `renderGoalComments`) or in
  the test's DOM inspection.
- Investigation so far (all verified in code, no bug found yet):
  - Harness `installFetch` calls route `body` functions with only
    `(url)` — the test's POST route `body: (url, options) => ...`
    dereferences `options.body`, so `options` is `undefined` and the
    route function throws a TypeError inside the mocked fetch. That
    rejection propagates out of `api.request` (the `.catch(() => ({}))`
    only guards `response.json()`), so `addGoalComment`'s catch runs
    (`setMessage(err, "error")`) and the thread refresh never happens.
    **Root cause: the POST route's body function must read the posted
    text from `fetchMock.calls` (the harness records
    `{ method, url, options }` per call) instead of a second callback
    argument.**
  - `textContent` getter, `clear()`, `removeChild`, `formatDate`,
    `attachStreams` (stream stub is safe), `openGoal`/`setGoalTab`
    ordering all checked and look correct.

### This iteration (fix + verification)

- Fixed the POST route in the "adding a comment" test: the harness
  passes only `(url)` to body functions, so the route now reads the
  posted text from `fetchMock.calls` (last POST to
  `/api/board/cards/g3/comments`, `JSON.parse(c.options.body).text`).
- Re-ran `node tests/board.test.js`: **72 passed, 0 failed**.
- Ran the full JS suite `node tests/run-all.js`: **12/12 test files
  passed** (board, chat, confirm, css, dom, events, feeder, goals,
  main, nav, runs, settings).
- Python suite not run: Goal 42 is frontend-only (static js/css/html),
  no server code touched.

### Next step

None — goal complete. Committed.
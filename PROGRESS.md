# Goal 62 progress — browser-faithful `children` in the test harness

## Status: COMPLETE — suite is DELIBERATELY RED with exactly the expected failures

### Done this iteration (iteration 4 — final)

1. **Fixed the unhandled-rejection crash**: added a
   `process.on("unhandledRejection", ...)` handler at the top of
   `tests/harness.js` that logs `"unhandled rejection" + reason` and does
   NOT exit (browser-faithful: a browser reports uncaught errors and keeps
   running; Node's default kills the process). The click listener at
   board-pipeline.js:257 fires `loadStepTranscript` without awaiting it,
   so the `children.find` TypeError at board-pipeline.js:326 became an
   unhandled rejection that killed the runner before it printed results.
   With the handler, board-pipeline.test.js now reports failures instead
   of crashing. Runner exit-code semantics unchanged (non-zero when any
   test fails).
2. **Ran `node tests/run-all.js`** (8.4s): 13/15 files pass; the ONLY
   failures are the 7 expected reds below — every one a
   `children.find is not a function` TypeError in app code
   (chat.js / board-pipeline.js). No other failures anywhere.
3. **Ran `python run_tests.py`**: Python side fully green —
   `RESULT: PASS (65 python modules, 1417 tests, 0 failures)`. The
   overall `RESULT: FAIL (js: FAIL)` is the deliberate red JS suite.
4. **Verified no app code changed**: `git status ralphman/static/js/`
   is clean.

### Expected-red tests for goal 63 (exact names + errors)

**chat.test.js** (4 failures — all from `chat.js:515
updateListItemTitle`, `TypeError: el.chatList.children.find is not a
function at updateListItemTitle (chat.js:515:37)`):

1. `chat_updated renames the list item title in place` — assertion
   failure "expected First to be Renamed" (the stub's events.js-mirroring
   try/catch swallowed the TypeError; console.error shows
   `event handler failed for chat_updated TypeError: el.chatList.children.find
   is not a function`).
2. `chat_updated renames the list item without throwing in the browser DOM`
   (NEW regression test) — assertion failure "expected length 0, got 1"
   (one captured console.error, same TypeError).
3. `chat_updated updates the open chat's header title` — "expected First
   to be Renamed" (same swallowed TypeError).
4. `chat_updated for another chat leaves the open header alone` —
   "expected Second to be Other Renamed" (same swallowed TypeError).

**board-pipeline.test.js** (3 failures):

5. `expanding a step line loads the transcript once` — assertion failure
   "expected length 1, got 0" (0 !== 1); underlying
   `TypeError: step.children.find is not a function at findStepTranscript
   (board-pipeline.js:326:26) at loadStepTranscript
   (board-pipeline.js:305:23)` surfaces as an unhandled rejection (logged
   by the harness handler) because the click listener does not await it.
6. `a live pipeline_event appends to an expanded transcript, deduped by
   seq` — "expected length 2, got 0" (0 !== 2); same
   `findStepTranscript` TypeError (board-pipeline.js:326).
7. `pipeline lifecycle events update the rendered rows in place` — raw
   `TypeError: div.children.find is not a function` (updateRunLine /
   updateStepLine / updateProposalStatus sites, board-pipeline.js:406/417/
   429/432; emitted via streamStub with no try/catch, so it fails as a
   test failure).

Goal 63 (wrap the 7 app-side `.children.find` sites with
`Array.from(...)` or equivalent) should turn all 7 of these green while
keeping everything else green.

---

## Old record (iteration 3)

### Done this iteration (iteration 3)

1. **chat.test.js streamStub now mirrors events.js dispatch**: its `emit`
   wraps each handler in try/catch and calls
   `console.error("event handler failed for " + type, err)` (verified
   against events.js:48-58 `dispatch`).
2. **New regression test added** in chat.test.js (right after "chat_updated
   renames the list item title in place", ~line 1373): "chat_updated
   renames the list item without throwing in the browser DOM" — captures
   console.error around `streamStub.emit("chat_updated", ...)`, asserts
   zero captured errors AND the list item title updated.
3. **Harness `FakeElement.click` now try/catches each listener** (browser-
   faithful: listener exceptions never propagate to the dispatcher; logged
   via `console.error("click handler failed", err)`). Verified with a
   standalone node snippet that a throwing click handler no longer kills
   the process.
4. **Ran `node tests/run-all.js`** (8.4s). Current results:
   - **chat.test.js: 61 passed, 4 failed** — the expected reds:
     - `chat_updated renames the list item title in place` —
       "expected First to be Renamed" (handler threw; stub swallowed it;
       console.error shows `TypeError: el.chatList.children.find is not a
       function at updateListItemTitle (chat.js:515:37)`).
     - `chat_updated renames the list item without throwing in the browser
       DOM` (NEW) — "expected length 0, got 1" (one captured console.error,
       same TypeError).
     - `chat_updated updates the open chat's header title` — "expected
       First to be Renamed" (same swallowed TypeError).
     - `chat_updated for another chat leaves the open header alone` —
       "expected Second to be Other Renamed" (same swallowed TypeError).
   - **board-pipeline.test.js: CRASHES the process** (exit 1, no summary).
     Root cause identified: `loadStepTranscript` is **async**; the
     `children.find` TypeError at board-pipeline.js:326 (via
     `findStepTranscript`) becomes an **unhandled promise rejection**
     (the click listener at board-pipeline.js:257 does not await it), and
     Node's default unhandledRejection behavior kills the process before
     the runner prints results. Crash site: test line 166
     (`stepLine(11).click()` in "expanding a step line loads the
     transcript once"). The click try/catch does NOT help because the
     throw is async, not synchronous. The lifecycle test (line 207) never
     gets to run.
   - All other 13 test files pass (15+24+29+16+11+15+19+9+17+6+11+27+66
     passed, 0 failed each).

### Remaining steps (in order) — ALL DONE in iteration 4

1. **Fix the unhandled-rejection crash** so board-pipeline.test.js reports
   failures instead of dying. Cleanest browser-faithful fix: in harness.js
   `run()` (or at module load), install
   `process.on("unhandledRejection", ...)` that logs the rejection (like a
   browser's uncaught-error report) and does NOT exit — the affected test
   then fails on its own assertion (e.g. transcript never populated).
   Alternative: make the two transcript tests await `flush()` after the
   click and assert, so the rejection surfaces as a test failure — but the
   process-level handler is more robust and browser-faithful. NOTE: keep
   the runner's exit code semantics (non-zero when any test fails).
2. Re-run `node tests/run-all.js`; confirm the ONLY failures are
   `children.find is not a function` TypeErrors in chat.js/board-pipeline.js
   app code. Expected board-pipeline reds: "expanding a step line loads
   the transcript once", "a live pipeline_event appends to an expanded
   transcript, deduped by seq" (findStepTranscript/appendPipelineEvent
   sites), and "pipeline lifecycle events update the rendered rows in
   place" (updateRunLine/updateStepLine/updateProposalStatus sites —
   these emit via streamStub with no try/catch, so they fail with the raw
   TypeError as a test failure). Verify board-fixtures.js `createStreamStub`
   (lines ~100-120) — decide whether it also needs the events.js try/catch
   mirror (the goal only requires it for chat.test.js; board-pipeline
   tests are expected to fail with the raw TypeError, which the goal
   explicitly anticipates).
3. Run `python run_tests.py` — must be fully green (untouched by this goal).
4. Record the exact failing test names + error messages in this file for
   goal 63, then commit.

### Old record (iteration 2)

1. **Repaired the 12 corrupted settings.test.js lines** — all now read
   `Array.from(pipelineRows()[N].children).find(` (verified via grep;
   `Array.from([0-9)]` matches 0).
2. **Wrapped all 33 continuation-line sites** (`X.children` + newline +
   `.find(`/`.filter(`) in board-feature-dialog / board-goal-dialog /
   board-pipeline / board-render / settings with `Array.from(...)`.
   A first script attempt corrupted 38 lines by wrapping the whole
   `const X = ...` / `return ...` statement inside `Array.from(...)`;
   a follow-up script moved the prefix back outside. All test files now
   pass `node --check` (ALL_SYNTAX_OK). Grep confirms no unwrapped
   `.children.find/filter/map/forEach/indexOf/slice` and no trailing
   `.children` continuation lines remain in any *.test.js.
   NOTE: test files use CRLF line endings — any line-based script must
   split on `/\r?\n/` and rejoin with the detected EOL.
3. **Harness collection fixes (verified by direct node exercise)**:
   - `Symbol.iterator` trap now returns `() => target[Symbol.iterator]()`
     (spread/for-of work; previously threw "not iterable").
   - `__arr` staleness hook: the `children` getter rebuilds the cached
     collection when `_children` was reassigned (innerHTML/textContent
     setters, upgradeWith). `__arr` is served through the get trap
     (defineProperty on the proxy violated invariants).
   - Verified: length, numeric index, `item()`, spread, for-of all work;
     `find`/`filter`/`indexOf` throw TypeError; reassignment via
     `innerHTML = ""` / `textContent =` invalidates the cache correctly.
4. **Verified remaining test-side `.children` uses are browser-valid**:
   numeric index, spread, destructuring, `toHaveLength`, `.length` only.
   `FakeElement.find(predicate)` is a harness method (harness.js:632),
   NOT an array method — `button.find(...)` / `messageDivs()[0].find(...)`
   calls in chat.test.js etc. are fine unchanged.

### Previous iteration record

### Done this iteration

1. **`tests/harness.js` migrated (complete)**:
   - Added `makeHTMLCollection(arr)` — a Proxy over the internal array
     exposing only `length`, numeric index get, `item()`, `namedItem()`,
     `Symbol.iterator`, plus `ownKeys`/`getOwnPropertyDescriptor` delegation
     (so spread works). Everything else falls through to `undefined`, so
     `children.find(...)` throws TypeError exactly like a browser.
   - `FakeElement` now stores `this._children = []` (constructor, shadow
     root, `textContent` setter, `innerHTML` setter both branches,
     `upgradeWith` hand-off) and exposes a cached `children` getter
     returning the collection view.
   - All internal mutation/read sites migrated to `_children`:
     `appendChild`, `insertBefore`, `removeChild`, `nextSibling`,
     `_upgradeOnInsert`, `upgradeWith` (parent swap + `Object.keys` skip
     list now `_children`), `buildDom`'s post-parse `upgrade()` swap.
     Harness read sites (`textContent` getter, `fullText`, `firstChild`,
     `getElementById`, `querySelectorAll`/`find`/`findAll` walks, `link()`
     recursion, `[...node.children]`) keep working via the collection.
   - `node -e "require('./harness.js')"` loads cleanly.

2. **Test-side `Array.from(...)` migration (60 same-line sites applied,
   but 12 sites in settings.test.js are still CORRUPTED — see below)**.
   The continuation-line sites (`X.children\n  .find(` in
   board-feature-dialog / board-goal-dialog / board-pipeline /
   board-render / settings) were NOT yet wrapped — they still call
   `.find`/`.filter` directly on the collection and will fail.

### KNOWN BROKEN STATE (must fix first thing next iteration)

- **settings.test.js has 12 corrupted lines** of the form
  `pipelineRows()[Array.from(0].children).find(` (invalid syntax — the
  repair regex's receiver class lacked `[`). They are at lines 310, 313,
  344, 352, 356, 364, 394, 455, 470, 482, 498, 972. Fix with a literal
  replace, e.g. `pipelineRows()[Array.from(0].children).find(` →
  `Array.from(pipelineRows()[0].children).find(` (same for indices 1/2).
  Verify with `grep -rn "Array.from([0-9)]" *.test.js` → must be 0.
- The 5 `rows[N].children.find(` sites in settings.test.js were already
  repaired correctly; only the `pipelineRows()[N]` ones remain.
- Continuation-line sites still to wrap (pattern: line ends with
  `<receiver>.children`, next line starts with `.find(`/`.filter(`):
  board-feature-dialog.test.js (59, 61, 77, 98, 219, 223),
  board-goal-dialog.test.js (40, 397, 403),
  board-pipeline.test.js (100, 109, 114, 129, 152, 170, 226, 252),
  board-render.test.js (70, 80, 85, 93, 97, 109, 117, 122, 143, 145,
  163, 167, 273, 362, 453, 498), settings.test.js (296).
  NOTE: a receiver regex must include `[` and `(` in its character class
  (e.g. `[A-Za-z0-9_$\[\]().]+`) or use a line-based approach — the
  previous attempt without `[` silently mis-captured `rows[0]` as `0]`.
  Simplest safe approach: for each such line, replace the trailing
  `.children` + newline + `.find(` with `Array.from(<line-so-far>
  .children).find(` computed per-line without regex capture groups.

### Remaining steps (in order)

1. ~~Repair the 12 corrupted settings.test.js lines~~ DONE.
2. ~~Wrap continuation-line sites~~ DONE (33 sites).
3. Add the console.error-capture regression test in chat.test.js:
   make its streamStub `emit` mirror events.js dispatch (try/catch +
   `console.error("event handler failed for " + type, err)`), capture
   console.error, assert zero captured errors AND the list item title
   updated. See board-fixtures.js `createStreamStub` (~lines 98-120).
4. Run `node tests/run-all.js`; confirm the ONLY failures are
   `children.find is not a function` TypeErrors in chat.js/board-pipeline.js
   app code (expected-red: chat_updated rename tests + pipeline
   lifecycle/transcript tests). Run `python run_tests.py` — must be green.
5. Record exact failing test names + error messages in this file for
   goal 63, then commit.

### Old remaining steps (superseded)

1. Repair the 12 corrupted settings.test.js lines (literal replaces).
2. Wrap the continuation-line sites listed above with `Array.from(...)`.
3. Add the console.error-capture regression test in chat.test.js
   (streamStub emit must mirror events.js try/catch +
   `console.error("event handler failed for " + type, err)`; assert zero
   captured errors AND the list item title updated). See
   board-fixtures.js `createStreamStub` (~lines 98-120).
4. Run `node tests/run-all.js`; confirm the ONLY failures are
   `children.find is not a function` TypeErrors in chat.js/board-pipeline.js
   app code (expected-red: chat_updated rename tests + pipeline
   lifecycle/transcript tests). Run `python run_tests.py` — must be green.
5. Record exact failing test names + error messages in this file for
   goal 63, then commit.

## Verified facts (from reconnaissance)

## Verified facts

### App code (must NOT be touched — goal 63 fixes these)
- `static/js/chat.js:515` — `el.chatList.children.find(...)` in
  `updateListItemTitle` (1 site).
- `static/js/board-pipeline.js` — 6 sites: `findStepTranscript` (~line 326),
  history-placeholder lookup in `appendPipelineEvent` (~line 341),
  `updateRunLine` (~406), `updateStepLine` (~417), `updateProposalStatus`
  (~429 and ~432).
- Other `.children` uses in app code are browser-valid (numeric index,
  `for...of`, spread, `.length`) — confirmed, leave alone.

### Harness (`tests/harness.js`, 894 lines)
- `FakeElement` constructor sets `this.children = []` (line ~179).
- Internal mutation sites to migrate to `_children`: constructor,
  `attachShadow` (shadow root also gets `children = []`), `textContent`
  setter, `innerHTML` setter (both branches), `appendChild`, `insertBefore`,
  `removeChild`, `_upgradeOnInsert`, `upgradeWith` (identity swap:
  `parent.children.indexOf/push/[i]=`, `this.children = []`), `buildDom`'s
  post-parse `upgrade()` swap (`node.children.indexOf/[i]=`).
- Internal read sites that keep working via the collection (iteration /
  numeric index / `.length`): `textContent` getter, `fullText`, `firstChild`,
  `nextSibling`, `getElementById`, `querySelectorAll`/`find`/`findAll` walks,
  `upgradeWith`'s `link()` recursion, `buildDom`'s `link()` and
  `[...node.children]`.
- `parseFragment` only uses `appendChild` — no direct `children` mutation.
- Plan: `FakeHTMLCollection` = Proxy over internal array exposing only
  `length`, numeric index get/set, `item()`, `namedItem()`, and iteration
  (get `Symbol.iterator` returning the array's iterator; `ownKeys`/
  `getOwnPropertyDescriptor` delegating to the array so spread works).
  Everything else (find/filter/map/forEach/indexOf/slice/push/splice)
  falls through to `undefined` → TypeError on call, exactly like a browser.

### Test-side migration sites (verified counts of array-method calls on `.children`)
- `settings.test.js`: 29 (lines 132,135,142,170,191,203,207,256,261,270,
  296,310,313,317,331,334,344,352,356,364,367,394,406,422,426,455,470,482,
  498,972 — note 296 is a `.filter` on its own line).
- `board-pipeline.test.js`: 9 (27,31,144,148,189,203,228,231,254).
- `board-render.test.js`: 9 (29,33,131,354,388,390,392,394,420).
- `board-goal-dialog.test.js`: 4 (28,32,395,428).
- `board-feature-dialog.test.js`: 3 (28,32,69).
- `chat.test.js`: 5 (134,382,415,924,928).
- `runs.test.js`: 1 (346 — `bubble.shadowRoot.children.find`).
- `goals.test.js`: 0 array-method calls (only index/spread/length) — no
  migration needed.
- `dom.test.js`: only `toHaveLength` on `.children` — works unchanged.
- Additional non-array-method sites that still need `Array.from` because
  they are destructured or iterated with `for...of` over the collection
  (destructuring works via iterator, but `for...of` also works — only
  destructure sites need checking): `chat.test.js` line 380
  (`const [firstItem, secondItem] = ...children` — works via iterator, no
  change needed), `runs.test.js` 142/212 (same pattern — fine).
- `messageDivs()` in chat.test.js (line 90-92) returns the collection;
  callers use `toHaveLength` and numeric index only — fine unchanged.

### Regression-test context
- `chat.test.js` "chat_updated renames the list item title in place"
  (~line 1343): uses `streamStub.emit` which calls handlers directly with
  NO try/catch — so once the harness is faithful this test fails with the
  raw TypeError. The new console.error-capture test must make
  `createStreamStub().emit` mirror events.js dispatch (try/catch +
  `console.error("event handler failed for " + type, err)`), capture
  console.error, and assert zero captured errors + title updated.
- `board-pipeline.test.js` "pipeline lifecycle events update the rendered
  rows in place" (~line 207): exercises `updateRunLine`/`updateStepLine`/
  `updateProposalStatus` via `streamStub.emit` (no try/catch) — will fail
  with raw TypeError. The transcript tests ("expanding a step line loads
  the transcript once", "a live pipeline_event appends...") exercise
  `findStepTranscript`/`appendPipelineEvent` and will also fail — record
  them as expected-red too.
- board-fixtures.js `createStreamStub` (lines ~98-120) also emits without
  try/catch.

## Next step (concrete)

1. Edit `tests/harness.js`: add `FakeHTMLCollection` (Proxy), rename
   `FakeElement.children` field to `_children` + add a `children` getter
   returning the collection view; migrate all mutation sites listed above.
2. Apply `Array.from(...)` wraps at the 60 verified test-side sites
   (counts above).
3. Add the console.error-capture regression test in `chat.test.js`
   (make its streamStub emit mirror events.js try/catch + console.error).
4. Run `node tests/run-all.js`; confirm the ONLY failures are
   `children.find is not a function` TypeErrors in chat.js/board-pipeline.js
   app code (expected-red: the chat_updated rename tests + the pipeline
   lifecycle/transcript tests). Run `python run_tests.py` — must be green.
5. Record exact failing test names + error messages in this file for
   goal 63, then commit.
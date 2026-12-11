# Goal 57: Extract shared helpers from board.js into board-helpers.js

Depends on nothing. First step of the board.js split (goals 57-61).
Frontend-only change (`ralphman/static/js/` + `static/partials/foot.html`
+ `ralphman/tests/load.js`). No behavior changes.

## Why

`ralphman/static/js/board.js` is 2,166 lines (~85 KB) — roughly 4x the
next-largest production file. The loop exhausts its step budget just
reading the file. The plan (goals 57-61) is to split it into sibling
modules along its existing commented section seams, then split
`board.test.js` to mirror the structure. This goal is the first, smallest
step: pull the small shared helpers out so the later extractions have a
clean home for them and a proven wiring pattern to follow.

## Current structure (verified)

`board.js` is one `createBoardModule(deps)` closure. Its sections, by
line marker (verify against current code — line numbers drift):

- `// -- helpers` (~160): `truncate`, `formatDate`, `setMessage`
- `// -- board rendering` (~189)
- `// -- drag and drop` (~386), `// -- moves` (~423)
- `// -- system controls` (~449)
- `// -- feature dialog` (~536)
- `// -- feature dialog: pipeline section` (~723)
- `// -- live pipeline updates` (~1002)
- `// -- goal dialog: events` (~1147) — includes the event-rendering
  helpers `buildEventNode`, `buildEventWrapper`, `buildToolCallBubble`,
  `buildCollapsible`, `noteText`, `textNode`, `isAtBottom`, `scrollBottom`
- `// -- goal dialog: the iteration rail` (~1430)
- `// -- goal dialog: history` (~1516)
- `// -- goal dialog: the "Goal" tab` (~1584)
- `// -- goal dialog: open/close` (~1859)
- `// -- SSE wiring` (~1980), `// -- refresh` (~2083), `// -- wiring` (~2122)

The event-rendering helpers are used by BOTH the pipeline section and the
goal dialog (e.g. `buildEventNode` is called at ~991 in the pipeline live
update and ~1162/~1419 in the goal dialog). They are the natural shared
core.

## What to build

1. **Create `ralphman/static/js/board-helpers.js`** — `"use strict";`, a
   plain browser script (no ES modules / imports; same convention as the
   other `static/js` files, which are loaded as ordered `<script>` tags
   and share the global scope). Move these helpers out of
   `createBoardModule` into it as top-level function declarations:
   - `truncate`, `formatDate`, `setMessage`
   - `textNode`, `isAtBottom`, `scrollBottom`, `noteText`
   - `buildEventNode`, `buildEventWrapper`, `buildToolCallBubble`,
     `buildCollapsible`

   Keep each function's body identical. If a helper closes over module
   state (e.g. `setMessage` writes to a message element), pass what it
   needs as a parameter or have it resolve the element itself — do NOT
   leave a hidden dependency on `createBoardModule`'s closure. Audit each
   moved function for closure variables and make them explicit.

2. **Wire the script tag**: add
   `<script src="js/board-helpers.js"></script>` to
   `ralphman/static/partials/foot.html` BEFORE the `js/board.js` tag
   (order matters: helpers must be defined before board.js runs).

3. **Wire the test loader**: add `"board-helpers.js"` to the file list in
   `loadClientModules()` in `ralphman/tests/load.js`, before `"board.js"`.
   If any test references a moved helper by name, add it to the
   `__exports` `Object.assign` line in the same file.

4. **Delete the moved functions from board.js.** Because these are plain
   scripts sharing the vm context / window scope, the top-level function
   declarations in `board-helpers.js` are visible to `board.js` — no
   import/export plumbing needed.

5. **Verify**: `cd ralphman && node tests/run-all.js` — ALL test files
   must pass (currently 12/12 files, 66 tests green). Do not modify test
   expectations; only `load.js` wiring changes are allowed.

## Constraints

- No behavior changes. No renames of anything tests reference.
- Keep the diff mechanical — this is a pure move, not a redesign.
- Do not touch the goal dialog or pipeline sections beyond deleting the
  moved helper function bodies.
- Follow existing code style and comment conventions.

## Definition of done

- `ralphman/static/js/board-helpers.js` exists with the helpers above as
  top-level functions; `board.js` no longer defines them.
- `foot.html` and `tests/load.js` load `board-helpers.js` before `board.js`.
- `cd ralphman && node tests/run-all.js` fully green (12/12 files).
- `board.js` line count dropped by roughly the size of the moved helpers.
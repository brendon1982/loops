# Progress — Goal 57: extract shared helpers into board-helpers.js

## Status: COMPLETE — verified green, committed

## What was done (all iterations)

1. **Created `ralphman/static/js/board-helpers.js`** (260 lines) with the
   shared helpers as top-level function declarations: `truncate`,
   `formatDate`, `setMessage`, `textNode`, `isAtBottom`, `scrollBottom`,
   `noteText`, `buildEventNode`, `buildEventWrapper`,
   `buildToolCallBubble`, `buildCollapsible`. Bodies identical to the
   originals except `setMessage`, which now resolves `#board-message`
   itself via `byId()` (dom.js global) instead of taking the module's
   `el` map — board.js's 24 call sites all use the original 2-arg form
   `setMessage(text[, severity])`, so no call-site changes were needed.
2. **Deleted the moved function bodies from board.js** (2166 → 1954
   lines, −212).
3. **Wired the script tag**: `static/partials/foot.html` loads
   `js/board-helpers.js` immediately before `js/board.js`.
4. **Wired the test loader**: `tests/load.js` `loadClientModules()` loads
   `"board-helpers.js"` before `"board.js"`. No `__exports` additions
   needed (no test references a moved helper by name).
5. **chat.js shadowing fix**: tests/load.js loads all static/js files
   into one shared vm context, so board-helpers.js's top-level
   `formatDate` became a global. chat.js's module-local `formatDate`
   (identical body) was removed with a comment. chat.js's own
   `isAtBottom()` / `setMessage()` are function declarations inside
   `createChatModule` and still shadow the globals — untouched.

## Verification

- `cd ralphman && node tests/run-all.js` → **66 passed, 0 failed,
  12/12 test files, RESULT: PASS** (run after the final setMessage fix).
- board.js line count: 1954 (was 2166).
- No test expectations modified; only load.js wiring changed.

## Notes for future iterations (goals 58-61)

- The wiring pattern proven here: plain script, top-level declarations,
  load before board.js in both foot.html and load.js.
- Helpers that need board state take it as an explicit parameter
  (`expandedSeqs` Set passed to buildEventNode / buildToolCallBubble /
  buildCollapsible).
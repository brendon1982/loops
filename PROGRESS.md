# Progress

## Done

1. **Harness content growth** (`ralphman/tests/harness.js`):
   - `FakeElement` now defines `clientHeight = 0` alongside
     `scrollTop` / `scrollHeight` (also satisfies
     `goals/fake-element-client-height.md`).
   - Added `_childHeight` (default 0): pixels each direct child adds to
     `scrollHeight` on append. `appendChild` / `insertBefore` grow
     `scrollHeight` by `_childHeight`; the `textContent` setter grows it
     by one line per `\n` in appended text (feeder-style `+=`).
   - `scrollHeight` remains a plain field so tests can still set it
     directly.

2. **Chat tests** (`ralphman/tests/chat.test.js`):
   - "keeps the view pinned to the bottom" and "does not move the scroll
     position when the user scrolled up" now set `area._childHeight = 60`
     so the fake DOM grows `scrollHeight` on append like a real browser,
     and assert the growth (`scrollHeight` 300 → 360).
   - New regression test "follows a tall message when the view is exactly
     at the bottom": user exactly at the bottom, 60px message (taller
     than the 40px `BOTTOM_THRESHOLD`) arrives; the view must follow to
     the new bottom.

3. **chat.js ordering fix** (`ralphman/static/js/chat.js`):
   - `appendMessage()` now captures `const stick = isAtBottom()` *before*
     `appendChild`, per `goals/chat-stick-to-bottom-fix.md`.

## Verification

- With the pre-fix `chat.js` (stashed), both stick-to-bottom tests fail
  with `200 !== 360` — the tests catch the ordering bug.
- With the fix, `node run-all.js`: **10/10 test files passed** (all
  suites green).
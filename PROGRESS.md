# Progress — Goal 77: optimistic in-place reorder on drop

## Done this iteration (iteration 6) — GOAL ACHIEVED

Root cause found and fixed. The two failing tests were **test bugs**, not
client bugs: the drop event was fired without a preceding dragover, so
`li.classList.contains("chat-drop-below")` was false and `dropPosition`
computed the *midpoint* position (1.5) instead of the past-the-end
position (3). The optimistic update ran correctly — it just applied
position 1.5, which keeps c1 before c2. The iteration-5 "one flush is not
enough" hypothesis was wrong; the probe showed the chain settles fine.

### Fix (tests only, chat.test.js)

- "a successful drop reorders the list optimistically without a refetch"
  and "the optimistic update is idempotent with chat_reordered": added a
  `dragover` at `clientY: 20` before the drop (the harness has no layout,
  so clientY >= 12 means "below" — see the comment in `onChatDragOver`),
  plus an assertion that the indicator is `chat-drop-below`, and a second
  `await flush()` to let the un-awaited `reorderChat` chain settle.
- The failure-path tests were already correct (midpoint position is still
  a valid reorder; the API rejects it regardless).

### Verification

- `node tests/chat.test.js`: **76 passed, 0 failed**.
- `python run_tests.py`: **16/16 test files passed, RESULT: PASS**.

## Definition of done — met

- Dropping a chat reorders the list instantly in the dragging tab
  (optimistic update in `reorderChat()`, chat.js), with no refresh needed;
  failures snap back via the existing refresh path; the suite is green.
- Client-side only; `events.js` untouched; the `chat_reordered`
  subscription stays for goal 78 and the local update is idempotent with
  it (both just set `chat.position` and re-sort).

## Files changed (uncommitted at end of iteration 5, committed now)

- `ralphman/static/js/chat.js` — optimistic update in `reorderChat()`.
- `ralphman/tests/chat.test.js` — 3 new tests + `chatsFixture()` helper +
  dragover-before-drop fix in the two optimistic tests.
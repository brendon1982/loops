# Goal 51: Fix the browser-breaking `children.find` calls in app code

Depends on goal 50 (the browser-faithful harness + the red
regression tests). Do not start until goal 50's expected-red state is
confirmed in PROGRESS.md.

## The bug

App code calls `element.children.find(...)` in 7 places. In a real
browser `children` is an HTMLCollection with no `find` method, so
every call throws `TypeError: ...children.find is not a function`.
Confirmed in production via Chrome DevTools: the `chat_updated`
rename event reaches the browser, the `chat.js` handler throws inside
the stream's dispatch try/catch (swallowed, logged to console), the
chat list item never updates, and the stale title only corrects on
the next `refresh()`.

Goal 50 made the harness browser-faithful so these failures are now
observable in the JS test suite (the red tests listed in goal 50's
PROGRESS.md notes).

## What to fix

The 7 sites (verify line numbers against current code):

1. `ralphman/static/js/chat.js:413` — `updateListItemTitle`:
   `el.chatList.children.find((c) => c.dataset.chatId === ...)`.
   Fix with `el.chatList.querySelector('[data-chat-id="' + chatId +
   '"]')` (the keyed render stamps every item with its chat id; the
   harness's `querySelectorAll` already supports `[data-*="value"]`
   selectors including the dataset fallback).
2. `ralphman/static/js/board.js:979` — `findStepTranscript`:
   `step.children.find((c) => c.hasClass("board-pipeline-transcript"))`.
3. `ralphman/static/js/board.js:994` — history placeholder lookup:
   `container.children.find((c) => c.hasClass("board-history-empty"))`.
4. `ralphman/static/js/board.js:1058` — `updateRunLine`:
   `div.children.find((c) => c.hasClass("board-pipeline-run-line"))`.
5. `ralphman/static/js/board.js:1069` — `updateStepLine`:
   `div.children.find((c) => c.hasClass("board-pipeline-step-line"))`.
6. `ralphman/static/js/board.js:1081` — `updateProposalStatus`:
   `div.children.find((c) => c.hasClass("board-pipeline-proposal-status"))`.
7. `ralphman/static/js/board.js:1084` — `updateProposalStatus`:
   `div.children.find((c) => c.hasClass("board-pipeline-proposal-open"))`.

For the class-based lookups (sites 2-7), prefer
`Array.from(element.children).find(...)` or the element's existing
`find`/`querySelector` helper — whichever matches the surrounding
style. Do NOT add `find` to the harness collection (goal 50 forbids
it); the app must use browser-valid APIs only.

Also sweep `ralphman/static/js/**` for any other array-method call on
`.children` (`filter`, `map`, `forEach`, `indexOf`, `slice`, `some`,
`every`) — the audit found none beyond the 7 above, but re-verify
before declaring done.

## Constraints

- App code only: no harness changes, no test changes needed (the
  goal-50 regression tests are the acceptance criteria).
- Keep the in-place-update discipline (no full re-render, no flicker)
  in `updateListItemTitle`.
- Follow existing code style and comment conventions.

## Definition of done

- All 7 sites use browser-valid APIs; `grep -n "children\.find\|
  children\.filter\|children\.map\|children\.forEach\|children\.indexOf\|
  children\.slice" ralphman/static/js/` returns nothing.
- `node ralphman/tests/run-all.js`: fully green, including the
  goal-50 regression tests (the exact tests that were red per
  PROGRESS.md).
- `python run_tests.py` fully green.
- Manual sanity check (optional but recommended): reload the UI,
  create a chat, run one turn, stay on the chat — the inferred title
  should appear in the list within seconds, without switching chats.
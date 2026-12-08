# Goal

Fix the chat screen bug where the "Select a chat" empty state and the open
chat thread are both visible at the same time.

## Diagnosis (already established)

- `setPanelVisible()` in `ralphman/static/js/chat.js` correctly toggles the
  `hidden` class on `#chat-empty` and `#chat-thread`.
- `.hidden { display: none; }` lives in `static/css/base.css`, but
  `.chat-empty { display: flex; }` and `.chat-thread { display: flex; }` in
  `static/css/components.css` have equal specificity and are loaded later,
  so they override the hide rule. The `hidden` class has no visual effect
  on these two elements.
- Existing tests miss this because the harness's `hidden` getter only checks
  class membership, not computed styles.

## Acceptance criteria

- Opening a chat shows only the chat thread; the "Select a chat" empty state
  is not visible.
- With no chat selected (initial load, or after deleting the open chat),
  only the "Select a chat" empty state is visible; the chat thread is not.
- The fix is made in CSS (or JS) such that the `hidden` class reliably hides
  `#chat-empty` and `#chat-thread` regardless of stylesheet load order.
- A regression test is added that would fail if the hide rule were removed
  or overridden again (e.g. asserting the effective display rule for
  `.chat-empty.hidden` / `.chat-thread.hidden`, not just class membership).
- Existing chat tests still pass.
- The full JS test suite (`ralphman/tests/run-all.js`) passes.
- `PROGRESS.md` is updated with what was changed and how it was verified.

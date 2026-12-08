# Goal

Fix the chat screen showing both the "Select a chat" empty state and the chat thread at the same time, regardless of whether a chat is selected.

## Background (already investigated — do not re-investigate)

Root cause is in `ralphman/static/js/chat.js`, `setPanelVisible` (lines 17–20):

```js
function setPanelVisible(visible) {
  el.chatEmpty.classList.toggle("hidden", visible);   // inverted
  el.chatThread.classList.toggle("hidden", !visible); // inverted
}
```

The booleans are backwards. `open()` passes `true` and gets the correct result by accident; `remove()` passes `false` and produces the broken state (empty state visible AND thread visible). Once broken, it is sticky because nothing ever re-syncs the panels.

Secondary defects found during the investigation:

1. **No initial sync.** `setPanelVisible` is only called from `open()` and `remove()`. `refresh()` and view navigation never reconcile the panels with `state.selected`, so any drift persists until a page reload.
2. **Stale thread content.** When the selected chat is deleted, the old messages stay rendered inside the thread, so the broken state shows a ghost of the deleted chat.
3. **The regression test encodes the bug.** `ralphman/tests/chat.test.js`, test *"returns to the empty state when the open chat is deleted"* (~line 97), asserts `chat-empty.hidden` falsy and `chat-thread.hidden` truthy after deletion — exactly what the buggy code produces. It must be corrected, not just left passing.
4. **No cache headers on static files.** `server.py` `_serve_static` sends no `Cache-Control` header, so browsers may serve stale CSS/JS after fixes ship.

Note: the CSS specificity fix from commit `5955b65` (`.chat-empty.hidden` / `.chat-thread.hidden` rules in `components.css`) is correct and must be kept. Do not touch it.

## Required changes

1. **`ralphman/static/js/chat.js`**
   - Fix `setPanelVisible` so `visible === true` hides `chat-empty` and shows `chat-thread` (swap the two `toggle` force arguments).
   - Add a single sync function (e.g. `syncPanels()`) that derives panel visibility from `state.selected` and clears stale thread content (title, messages, message line) when nothing is selected. Call it from `refresh()` and from `open()`/`remove()` instead of scattering `setPanelVisible` calls, so the panels can never drift from `state.selected`.
2. **`ralphman/tests/chat.test.js`**
   - Fix the delete regression test's assertions to match correct behavior (after deleting the open chat: `chat-empty` visible, `chat-thread` hidden).
   - Add a test that after deleting the open chat, the thread's stale content (messages/title) is cleared.
   - Add a test that `refresh()` re-syncs the panels with `state.selected` (e.g. selection dropped because the chat vanished from the list → empty state shown, thread hidden).
3. **`ralphman/server.py`**
   - Add a `Cache-Control: no-cache` header (or equivalent) to `_serve_static` responses so fixed assets are not served from a stale browser cache.
   - Add/extend a test in `ralphman/tests/test_server.py` asserting the header is present on static responses.

## Acceptance criteria

- `cd ralphman && node tests/run-all.js` passes with all test files green, including the corrected and new chat tests.
- `cd ralphman && python -m unittest discover -s tests -p "test_*.py"` passes.
- The delete-flow test demonstrably fails against the old buggy `setPanelVisible` (verify by temporarily reverting the fix, running the test, then restoring the fix).
- After deleting the open chat, the UI shows only the "Select a chat" empty state with no leftover messages.
- Static file responses include a `Cache-Control` header.
- The `.chat-empty.hidden` / `.chat-thread.hidden` CSS rules from commit `5955b65` remain untouched.
# Progress

## Goal 45: Chat list tooltip with the full chat name — DONE

Changes:
- `ralphman/static/js/chat.js`:
  - Added `setItemTitle(button, titleSpan, title)` helper: sets the title
    span's text and the item button's `title` attribute (native tooltip)
    together, with the same `|| "Chat"` fallback as before.
  - `buildChatItem`'s `update()` now calls the helper (covers build and
    keyed re-render).
  - `updateListItemTitle` (in-place `chat_updated` rename patch) now calls
    the helper too, so the tooltip stays in sync without a re-render.
- `ralphman/tests/harness.js`: added a `title` property on FakeElement
  that reflects to/from `attributes.title`, mirroring the browser.
- `ralphman/tests/chat.test.js`:
  - New test: each item button carries the full-name tooltip; the title
    span itself does not.
  - Extended the `chat_updated` in-place rename test to assert the
    tooltip updates without a re-render.

Verification: `node ralphman/tests/run-all.js` — 12/12 files passed.
# Goal 45: Chat list — tooltip with the full chat name

Chat names in the chat list are ellipsised by CSS
(`.chat-item-title { overflow: hidden; text-overflow: ellipsis;
white-space: nowrap; }` in `ralphman/static/css/chat.css`), so long
names are cut off with no way to read them. Add the native browser
tooltip (`title` attribute) showing the full chat name when hovering
a chat list item.

Scope is deliberately limited to the chat list; other ellipsised
titles (board goal rows, feature cards) are out of scope and can
reference this pattern later.

## Design

- Attach the `title` attribute to the whole `.item-button` (not just
  the `.chat-item-title` span), so hovering anywhere on the item —
  name line or date line — shows the full name. The Delete button is
  a sibling of the item button, so there is no conflict.
- Native tooltip is fine (no custom styling, no conditional
  "only when truncated" measurement).
- Plain property assignment (`button.title = ...`); no HTML injection
  risk.

## The one care point: two update sites

The item's title text is set in **two** places in
`ralphman/static/js/chat.js`, and the tooltip must be kept in sync in
**both**:

1. `buildChatItem`'s `update()` closure (~line 388) — sets
   `title.textContent` on build and keyed re-render.
2. `updateListItemTitle` (~line 400) — patches the title span in
   place when a `chat_updated` rename event arrives (auto-classifier
   or the `chat_rename` tool), without re-rendering the list.

If the tooltip is only set in site 1, a renamed chat shows a stale
tooltip until the list happens to re-render. Set the tooltip in both
places (or factor a tiny helper that sets text + tooltip together and
call it from both).

## Scope

1. `ralphman/static/js/chat.js`: set the tooltip in both update sites
   (or via a shared helper); value is the chat's title, falling back
   to "Chat" exactly as the text does.
2. No CSS changes needed (the native tooltip is browser-rendered).
3. No API changes.

## Explicitly out of scope

- Tooltips on board goal rows / feature card titles.
- Custom-styled tooltips or "only when truncated" logic.
- The open chat's header title (`#chat-title`).

## Acceptance criteria

- Hovering any chat list item shows the full chat name as a tooltip.
- After a rename (via `chat_updated`), the tooltip shows the new name
  without requiring a list re-render.
- Short names still render exactly as today.
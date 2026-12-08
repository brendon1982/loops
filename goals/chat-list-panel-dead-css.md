# Goal

Remove or reconcile the dead `.chat-list-panel { max-width: 420px }` rule.

In `ralphman/static/css/chat.css`, `.chat-list-panel` sets
`max-width: 420px`, but the `.view` grid in `ralphman/static/css/layout.css`
fixes the first column at 320px, so the max-width never applies.

## Acceptance criteria
- The dead rule is either removed or made meaningful (e.g. the grid column
  and the max-width agree on the intended width).
- The chat list panel renders at the intended width with no visual change
  unless a deliberate width change is made.
- No other layout regressions in the chat, goals or logs views (they share
  the `.view` grid).
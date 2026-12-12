# Goal 57: `content-visibility: auto` on chat messages

Chat threads can grow to thousands of messages after compaction cycles.
The scroll/render lag comes from the browser laying out and painting
every message element. This goal applies the native CSS containment
technique `content-visibility: auto` to chat message elements so the
browser skips layout, paint, and style recalc for off-screen messages
entirely. No JavaScript changes; the DOM stays fully intact (all
messages remain in the DOM and in the scroll area, per the product
requirement).

## Background

`content-visibility: auto` makes the browser skip rendering work for
elements that are far outside the viewport. Paired with
`contain-intrinsic-size`, the element still occupies a plausible slice
of scroll space, and the `auto` keyword makes the browser remember the
last-rendered size of each element so scrollbars stay stable even with
variable-height content (markdown, code blocks, tool bubbles).

Browser support: Chrome/Edge (long-standing), Firefox 125+, Safari 18+.
Older browsers simply ignore the declarations — graceful degradation.

## Change

In `ralphman/static/css/chat.css`, add to the `.chat-message` rule
(the shared base class every message wrapper carries — see
`buildCollapsibleBubble` and `appendMessage` in
`ralphman/static/js/chat-messages.js`):

```css
.chat-message {
  /* existing declarations unchanged */
  content-visibility: auto;
  contain-intrinsic-size: auto 200px;
}
```

Notes and constraints:

- **Do not change any existing declarations** in the rule; this is
  purely additive.
- The `auto 200px` form is required (not a bare `200px`): the `auto`
  keyword enables the browser's size caching, which keeps scroll
  position and scrollbar length stable across re-renders. 200px is a
  starting estimate; adjust only if manual testing shows scrollbar
  jitter, and record the chosen value and rationale in the commit
  message.
- Consider whether the same treatment should apply to the runs/logs
  view list items (`runs.js` renders event lists that can also grow
  large). If the runs view has an analogous per-item class in
  `ralphman/static/css/runs.css`, apply the same two declarations
  there. If the structure makes that risky (e.g. items are measured
  programmatically), skip it and note the decision in the commit
  message — the chat view is the required scope.
- Do NOT apply `content-visibility` to the scroll container itself
  (`.chat-messages`) or to the assistant wrapper's inner bubbles in a
  way that breaks the stick-to-bottom logic in `dom.js`
  (`isAtBottom`/`scrollBottom` read `scrollHeight`/`scrollTop`). The
  per-message application above is the safe scope.

## Verification

There is no JS test harness for CSS in this repo. Verify by:

1. Manual check: open a chat with many messages (or synthesize one by
   replaying a long chat), confirm scrolling is smooth and the
   scrollbar does not jump when scrolling quickly through history.
2. Confirm stick-to-bottom still works: with the view pinned to the
   bottom, a new streamed message keeps the view pinned; scrolling up
   during a stream is not interrupted.
3. Confirm expansion state restore still works: expand a tool bubble,
   trigger a full re-render (reopen the chat), confirm it is still
   expanded.
4. Run the full test suite (`run_tests.py`) before completing — the
   change is CSS-only, but the suite must stay green.

## Constraints

- CSS-only change (plus possibly `runs.css`); no JS behavior changes.
- No new files; no allowlist changes.
- Commit only when verified; concise commit message describing the
  technique and the chosen `contain-intrinsic-size` value.

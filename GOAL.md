# Goal MD-B: wire renderMarkdown into the chat view

Follow-up to MD-A (commit c7d4cfb), which landed the shared
`renderMarkdown()` utility in `ralphman/static/js/markdown.js`
(marked parse -> DOMPurify sanitize, null-safe, tested). This goal
wires that utility into the chat view so assistant messages render as
Markdown. Utility-only work is done; do not modify `markdown.js`,
the vendor files, or `load.js` unless a test forces a minimal fix.

## Current state

- `ralphman/static/js/chat.js` renders message bodies as plain text:
  - ~L304-305: streaming/final path —
    `div.appendChild(textNode("chat-message-body", message.content))`
  - ~L330: the other body path —
    `textNode("chat-message-body", message.content || "")`
- `renderMarkdown` is already loaded in `foot.html` (after the vendor
  scripts) and exported to the test harness via `load.js`.
- Chat styles live in `ralphman/static/css/chat.css`.

## What to build

1. **Render assistant message bodies as Markdown.** In `chat.js`,
   replace the plain-text body construction for assistant messages
   with `renderMarkdown(message.content)` assigned via `innerHTML`
   (the sanctioned path — `renderMarkdown` sanitizes; never assign
   raw `message.content` to `innerHTML`).
   - User messages: decide and document. Recommendation: keep user
     messages as plain text (the user types what they mean), OR
     render them too for symmetry — either is acceptable; state the
     choice in the completion notes.
   - Tool results, tool calls, and the "compacted" marker keep their
     current plain-text rendering. Do not Markdown-render those.

2. **Streaming behaviour.** While a message is streaming in, partial
   Markdown can render oddly (unclosed code fence, half-written
   emphasis). Requirements:
   - The message must remain readable mid-stream; no crashes, no
     layout explosions.
   - Acceptable strategies (pick one, document it): render Markdown
     on every update (simplest; flicker on partial fences is
     tolerable), or render plain text while streaming and Markdown on
     the final message. The final state must always be fully rendered
     Markdown.
   - Re-rendering on every stream chunk must not leak DOM nodes or
     duplicate messages (the existing dedupe-by-seq logic in
     `renderMessages` must keep working).

3. **CSS in `chat.css`.** Style rendered Markdown inside
   `.chat-message-body`: code blocks (background, padding, overflow
   wrap or horizontal scroll), inline code, headings (sized down —
   chat context, not document context), lists (indentation), links
   (visible, open sensibly), blockquotes, tables (if GFM tables
   appear — marked is configured with `gfm: true`). Keep the existing
   chat look intact for plain-text messages.

4. **Tests.** Extend `ralphman/tests/chat.test.js` (or add a focused
   test file registered in `run-all.js`):
   - An assistant message containing Markdown (heading, bold, fenced
     code) produces the expected rendered HTML in the message body.
   - A message containing `<script>` or `onerror=` markup does not
     produce live script/handlers (sanitization holds end-to-end).
   - Streaming: mid-stream partial Markdown does not throw; the final
     message renders fully.
   - User messages (per the decision in item 1) render as chosen.
   - Full suite green: `python run_tests.py`.

## Constraints

- `renderMarkdown` is the ONLY path from message content to
  `innerHTML`. No other new `innerHTML` assignments for message
  content.
- Do not edit `ralphman/static/js/vendor/*` or `markdown.js`.
- Do not change the message store: raw Markdown stays in storage;
  rendering happens only at display time.
- Keep changes inside the chat view and its CSS/tests.

## Definition of done

- Assistant messages in the chat render Markdown (headings, bold,
  lists, code blocks, links) with sensible chat-sized styling.
- Streaming messages stay readable and end fully rendered; no
  duplicate messages or DOM leaks.
- Sanitization verified end-to-end by tests; full suite passes.
- The user-message rendering choice and streaming strategy are
  documented in the completion notes.

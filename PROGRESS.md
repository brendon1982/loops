# Progress — MD-B: wire renderMarkdown into the chat view

## Iteration 2 — COMPLETE

Implemented, tested, full suite green (`python run_tests.py`: 18/18
files, RESULT: PASS).

### Changes

- `ralphman/static/js/chat.js`:
  - New `buildMessageBody(message)` helper: assistant messages get a
    `<div class="chat-message-body chat-message-markdown">` with
    `innerHTML = renderMarkdown(message.content || "")` (the only new
    innerHTML path; renderMarkdown sanitizes). All other roles keep
    the plain-text `textNode("chat-message-body", ...)` path.
  - Both body construction sites now call `buildMessageBody`: the
    tool-call wrapper's prose body (assistant role, when content is
    truthy) and the default user/assistant path.
  - Tool results, tool calls and the compacted marker are untouched.
- `ralphman/static/css/chat.css`: new `.chat-message-markdown` rules
  (two-level selectors, no !important, per the file's convention):
  paragraphs, headings sized down (0.9rem), list indentation, fenced
  code blocks (background, padding, horizontal scroll, inner code
  reset), inline code, links (var(--accent), underlined), blockquotes
  (muted left border), GFM tables (collapsed borders). Plain-text
  `.chat-message-body` (<pre>) styling unchanged.
- `ralphman/tests/chat.test.js`: five new tests in the "Chat view"
  suite:
  - assistant Markdown renders (H1, STRONG, PRE>CODE, 2 LI, A href);
  - sanitization end-to-end: `<script>` stripped, no `onerror`
    attribute, raw markup not present as text;
  - streaming: partial Markdown (unclosed fence) renders without
    throwing and stays readable; the final full message renders
    completely; replayed seq deduped (no duplicate divs);
  - user messages stay plain-text `<pre>` (no Markdown class, raw
    text verbatim);
  - tool results keep their plain path; tool-call wrapper prose is
    Markdown-rendered.

### Decisions (documented per the goal)

1. **User messages: plain text.** The user types what they mean; no
   Markdown interpretation. Only assistant bodies go through
   `renderMarkdown`.
2. **Streaming strategy: render Markdown on every assistant message
   event.** The server emits one event per *stored* message (no token
   deltas), so "streaming" is successive full-message events; partial
   Markdown (e.g. an unclosed fence) renders as best-effort HTML and
   stays readable — no crashes, no layout explosions. The final state
   is always fully rendered Markdown. Dedupe-by-seq is unchanged: each
   event appends a new div, replayed seqs are skipped, so no duplicate
   messages or DOM leaks.
3. **innerHTML discipline:** `renderMarkdown` output is the only new
   innerHTML assignment for message content; raw `message.content`
   never reaches innerHTML.

### Test note

The streaming test initially failed because it emitted partial and
final content with the *same* seq — the seq tracker correctly deduped
the second emit. Fixed by using distinct seqs (matching the real
server contract of one event per stored message) plus an explicit
replayed-seq dedupe assertion.

### Verification

- `node ralphman/tests/chat.test.js`: 85 passed, 0 failed.
- `python run_tests.py`: 18/18 test files passed, RESULT: PASS.
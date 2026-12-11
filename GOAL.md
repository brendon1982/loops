# Goal 75: Converge tool-call rendering on tool-bubble.js helpers

Depends on goal 72 (truncate lives in format.js; truncateText is
gone).

## Context

`ralphman/static/js/tool-bubble.js` already provides the shared
tool-call rendering helpers: `toolCallHint(name, args)` (the
"path/file_path/filename" key list + JSON fallback),
`toolCallSummary(call)` ("🔧 name — hint") and `toolCallDetail(call)`
("tool_call: name\n" + pretty JSON). `board-helpers.js`'s
`buildToolCallBubble` (~line 199) reimplements all three inline for
the board's event shape.

## What to build

1. **Adapt the shapes.** tool-bubble.js helpers read the OpenAI-style
   `{ function: { name, arguments } }` shape; the board event shape
   is flat `{ name, arguments, command }`. Either:
   - teach `toolCallSummary`/`toolCallDetail`/`toolCallHint` to
     accept both shapes (preferred — one small normalization at the
     top of each helper), or
   - add thin adapters in board-helpers.js.
   Pick whichever keeps tool-bubble.js's existing callers
   (runs.js, chat.js) untouched.

2. **Rewrite `buildToolCallBubble`** in `board-helpers.js` to use
   the shared helpers for the hint, the summary line and the detail
   text, keeping the board-specific bits: the `call.command` hint
   preference (run_command events carry the command outside the
   args) and the `buildCollapsible(event, summary, detail,
   expandedSeqs)` wrapper.

3. **Verify output parity.** The board's summary/detail strings must
   stay byte-identical where they already match tool-bubble's format
   (same "🔧 name — hint" truncation at 120 chars, same JSON
   pretty-print). Where the board deliberately differs (the command
   hint), keep the difference.

## Constraints

- Do not change tool-bubble.js's public behaviour for its existing
  callers (runs.js, chat.js) — their tests must pass unchanged.
- No new files; this is a convergence, not an extraction.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- The "path/file_path/filename" key list, the "🔧 name — hint"
  summary format and the "tool_call: name" detail format each exist
  in exactly one place (tool-bubble.js); buildToolCallBubble is a
  thin adapter over them; board and tool-bubble tests pass and the
  full suite is green.
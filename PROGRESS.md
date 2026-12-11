# Progress — Goal 75: converge tool-call rendering on tool-bubble.js helpers

## Done

- **tool-bubble.js**: added `normalizeToolCall(call)` which accepts both
  the OpenAI-style `{ function: { name, arguments } }` shape (chat.js,
  runs.js) and the board's flat `{ name, arguments, command }` shape.
  `toolCallSummary`/`toolCallDetail` now normalize through it;
  `toolCallHint` gained an optional third `command` parameter that
  overrides the hint (the board's run_command events carry the command
  outside the args). Existing two-arg callers are untouched.
- **board-helpers.js**: `buildToolCallBubble` is now a thin adapter —
  `toolCallSummary(call)` + `toolCallDetail(call)` + the board-specific
  `buildCollapsible(event, summary, detail, expandedSeqs)` wrapper. The
  inline reimplementation of the key list, summary format and detail
  format is gone.
- Output parity: the "🔧 name — hint" summary (truncate at 120 via
  format.js `truncate`) and the "tool_call: name\n" + pretty-JSON detail
  are byte-identical to the previous board implementation for all
  argument shapes (object, JSON string, unparseable string, missing).
  The command-hint preference is preserved via the hint override.

## Verification

- `node ralphman/tests/run-all.js`: 16/16 files, 66 tests pass.
- `python run_tests.py`: PASS (67 python modules, 1445 tests) + js PASS.

## Status

COMPLETE — committed.
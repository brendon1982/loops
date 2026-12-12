# Goal: Drop the summary echo from the compact tool's result

## Summary

The `compact` tool's result message currently echoes the model's own
summary back into the transcript. After compaction the model's context
contains the summary **twice**: once in the preserved assistant
tool-call arguments (the `tool_calls` array is never rewritten by
compaction) and once in the tool result. The echo is pure token
duplication and should be removed.

## Evidence / trace

- `tools/compact.py` — `compact()` returns:
  ```
  compacted N tool result(s)
  summary: <full summary again>
  (~X characters saved)
  ```
- `ralphman/chat_engine/context.py` — `build_chat_messages` group rule 4:
  the compact tool's own result message is never stripped (its
  `tool_call_id` is never in the compacted set), and the assistant
  message carrying the tool call is only dropped when its `tool_calls`
  array empties *and* its content is empty. Tool-call arguments are
  never rewritten. So the summary survives via the tool-call arguments
  at the same conversation position.
- `ralphman/chat_engine/turn.py` (~line 352) — after a successful
  compact, the API view is rebuilt from the store; the summary anchor
  comes from the preserved tool-call message, not the result echo.

## Change

In `tools/compact.py`, change the success return of `compact()` to keep
only the non-redundant confirmation metadata and drop the `summary: ...`
line:

```
compacted N tool result(s) (~X characters saved)
```

Keep:
- the stripped tool-result count,
- the `~X characters saved` note (including the "no net character
  savings" variant),
- all error paths unchanged.

Remove:
- the `summary: {summary}` line from the success result.

## Constraints

- Pure refactor of the result string only — no behavior change to
  recording, stripping, or the bus publish.
- Check tests that assert on the compact tool's result string (e.g.
  anything matching `summary:` in the result) and update expectations
  to the new format. Do not weaken assertions — the count and savings
  note must still be asserted.
- Run the narrowest test first (the compact tool's test file), then the
  full suite via `run_tests.py` / `run_tests_parallel.py` before
  completing.
- Commit only when the full suite passes, with a concise message.

## Acceptance criteria

- The compact tool's success result no longer contains the summary text.
- The count and character-savings note are still present.
- Full test suite passes.

# Goal 67: Carry usage through the log exporter into .ralph exports

Depends on goal 63 (board.db `events` payloads carry usage on
`model_message`).

`ralphman/log_exporter.py` converts board.db event rows into the
`.ralph` JSONL shape (`_to_event`) so exported runs render identically
in the Logs view. `model_message` becomes an `assistant` event with
`content` and `tool_calls` — and currently drops everything else in
the payload, including the new `usage` key.

## What to build

1. **`_to_event`**: carry `usage` from the `model_message` payload onto
   the exported `assistant` event, matching the shape goal 66 writes
   for native runs (same key, same None handling — the two formats
   must stay in sync so the Logs view cannot tell exported runs from
   native ones).

2. **Tests** (extend `test_log_exporter.py`):
   - a `model_message` row with usage exports an `assistant` line
     carrying it;
   - a row with `usage: None` (or absent) exports consistently with
     the goal 66 choice;
   - other event kinds are unaffected.

## Constraints

- Exported JSONL stays byte-compatible in shape with native `.ralph`
  logs (additive key only).
- Do not change the exporter's batching, side files, or config
  handling.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- Exported runs' `assistant` events carry usage exactly like native
  runs; a round-trip test proves the two shapes match.
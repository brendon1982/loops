# Goal 66: Record token usage in the old ralph loop's JSONL logs

Depends on goal 46 (already done: `shared/api_client.py::chat` — note
the old loop calls `ralph.chat`, which resolves through the package
namespace to the same shared client — attaches `message["usage"]`).

The legacy `ralph/` loop (the feeder path) writes `.ralph/<run>/
iter-NN.jsonl` directly via `append_jsonl` (`ralph/iteration.py`).
Its `assistant` event carries `{content, tool_calls}` and drops the
usage from the model response.

## What to build

1. **`ralph/iteration.py`**: include `"usage": message.get("usage")`
   in the `assistant` event written after each model call (around
   line 127). When usage is absent the key is present with value None
   — or, to keep the JSONL lean, omit the key entirely when None;
   pick one and apply it consistently (recommendation: always include
   the key, matching the event-payload contract used elsewhere).

2. **Tests** (extend the existing ralph loop tests, which patch
   `ralph.chat`):
   - fake chat returning usage: the `assistant` JSONL line carries it;
   - fake chat returning no usage: the line has `usage: None` (or no
     key, per the choice above) and is otherwise unchanged.

## Constraints

- The JSONL format is additive-only: existing readers (the Logs view,
  any external tooling) must keep working with old run directories.
- Do not change any other event's shape in the JSONL.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- Every `assistant` event in `.ralph` JSONL logs carries the model
  call's usage when the endpoint provides it.
# Goal 65: Fix pipeline step tokens — iteration count is not tokens

Bug found during the usage investigation. `ralphman/coordinator.py`
(around lines 722 and 758, `_run_review` and `_run_consolidation`)
calls:

```python
self.store.finish_pipeline_step(
    run_id, step_id, result.status,
    tokens=getattr(result, "iterations", None),
    ...)
```

The pipeline step's `tokens` column is being filled with the agent
run's **iteration count**, not token counts. The Runs/pipeline UI
renders this as "N tokens" (e.g. `board-pipeline.test.js` asserts
"1200 tokens" from a fixture), so every pipeline step line has been
reporting iterations as tokens.

Depends on goal 63 (agent runner model_message events carry usage),
which makes real numbers available.

## What to build

1. **Real token totals on `AgentResult`.** Add a `tokens` field to
   `ralphman/agent/runner.py::AgentResult` (default None/0),
   accumulated the same way as goal 64: sum `prompt_tokens +
   completion_tokens` across every model call's usage in the run,
   skipping unknown usage. Populate it on every return path
   (complete, failed, stopped, step limit).

2. **Coordinator passes tokens, not iterations.** Both
   `finish_pipeline_step` calls pass `tokens=result.tokens` (and keep
   `steps=result.steps`). The `iterations` count is not stored on the
   step today and should not be smuggled into the tokens column.

3. **Tests:**
   - agent runner with fake chats returning usage: `AgentResult.tokens`
     is the summed total; without usage it stays None/0;
   - coordinator with a fake runner: `finish_pipeline_step` receives
     the runner's token total, not its iteration count;
   - update any fixture/assertion in the JS or Python tests that
     encoded the old (wrong) semantics.

## Constraints

- No schema changes; the `tokens` column exists and keeps its meaning
  (tokens).
- Do not change `finish_pipeline_step`'s signature.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- Pipeline step lines report real token totals (or nothing when the
  endpoint omits usage); the iteration-count-as-tokens bug is gone
  and covered by a regression test.
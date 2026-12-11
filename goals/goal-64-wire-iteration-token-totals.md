# Goal 64: Wire per-iteration token totals into the iterations table

Depends on goal 63 (model_message events carry usage).

The `iterations` table (goal DB schema) has a `tokens` column and the
sink protocol's `iteration_finish(..., tokens=...)` accepts it — but
the loop engine never passes it, so the column is always NULL.
`ralphman/board_api.py` even documents this ("tokens is currently
always NULL"). With usage now on every model call, the engine can
accumulate real per-iteration token totals.

## What to build

1. **Accumulate in the loop engine** (`ralphman/loop/engine.py`):
   per iteration, sum `prompt_tokens + completion_tokens` across every
   model call's usage (skipping calls with unknown usage). Keep the
   running total in the iteration state.

2. **Pass it to the sink**: every `state.sink.iteration_finish(...)`
   call in the engine passes `tokens=<total>` (None when no call in
   the iteration reported usage). The `SqliteEventSink` already stores
   it via `COALESCE(?, tokens)`; no sink or schema change needed.

3. **Agent runner**: the runner does not call `iteration_finish` with
   tokens today and its runs are not loop iterations — leave the
   runner alone unless the accumulation is trivially shareable; do not
   invent a new contract here.

4. **Update the stale comment** in `ralphman/board_api.py` ("tokens is
   currently always NULL") to describe the new behaviour.

5. **Tests:**
   - engine with fake chats returning usage: `iteration_finish`
     receives the summed total per iteration (MemorySink assertions);
   - iterations where no call reports usage get `tokens=None`;
   - the total spans multiple steps within one iteration.

## Constraints

- No schema changes; the column exists.
- Do not change `iteration_finish`'s signature or the sink protocol.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- Completed loop iterations record real token totals in the
  `iterations` table, visible through the existing board API.
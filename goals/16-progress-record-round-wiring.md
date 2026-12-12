# Goal 16 — Progress record: coordinator round wiring

## Problem

Goal 15 adds a round dimension to `ProgressStore` (one row per
round, round-scoped reads/writes, `round=None` = concatenated view).
The coordinator still writes everything through the no-round API:
`pipeline.py` appends the `## Round N` header to the shared blob and
passes the same store to every review step and to consolidation, so
all agents write into one ever-growing string.

This goal wires the coordinator to the round-scoped API so each
round's content lands in its own row.

## Scope

1. **Round header** (`ralphman/coordinator/pipeline.py` line ~176):
   the `progress_store.append("## Round %d" % round_number)` call
   becomes a round-scoped write (e.g. `append(header, round=N)` or a
   dedicated `start_round(N)` method on the store if that reads
   better — prefer the existing `append` with the round parameter to
   keep the store API minimal).
2. **Review steps**: `_run_step` / `_invoke_agent` pass the current
   round through to the agent runner so the step's `progress_update`
   wiring (`ralphman/agent/steps.py` — `progress_read` /
   `progress_write` callables) is round-scoped: the step reads and
   writes only its round's row. The runner itself
   (`ralphman/agent/runner.py`) should not need changes if the
   wiring passes round-scoped callables — verify, don't change.
3. **Consolidation**: for this goal, consolidation keeps the
   concatenated view (`round=None`) — it sees all rounds as today.
   Round-aware consolidation is goal 17.
4. **The `progress_update` tool** (`tools/progress_update.py`): no
   changes. The tool is store-agnostic (it takes `read`/`write`
   callables); the round scoping lives in the wiring callables. The
   agent never learns rounds exist.

## Compatibility contract

- With one round, behavior is byte-identical to today.
- `test_coordinator_progress_record.py::
  test_record_persists_across_two_rounds` must pass unchanged: the
  concatenated view across rounds is preserved (round 1 content +
  round 2 content, in order, under their headers).
- The loop's goal DBs are untouched (the loop never passes a round).

## Tests

- Extend `ralphman/tests/test_coordinator_progress_record.py`:
  after two rounds, the store holds two rows; round 1's row is
  unchanged by round 2's writes; the concatenated `read()` still
  shows both rounds in order.
- Extend `ralphman/agent/tests/test_runner_progress*.py` if the
  round-scoped wiring changes what a step's `progress_update`
  writes (it should now land in the step's round row, not the
  shared blob).
- Run the full suite before completing.

## Out of scope

- Consolidation round-awareness / condensation (goal 17).
- A `step` dimension (per-agent records) — the record is per round,
  not per step.
- Changes to `tools/progress_update.py`.

## Dependencies

- Goal 15 (round-scoped store API).

## Loop budget

Target: ~10 iterations / ~50 steps. The wiring is a handful of call
sites; most of the budget is tests and the full suite run.
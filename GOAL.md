# Goal 24 — Fix iterations.steps storing a cumulative total instead of per-iteration count

## Problem

The goal DB's `iterations` table stores a **running total** of steps
across the whole goal run in the `steps` column, instead of the number
of steps taken in that iteration. The UI displays this per-iteration,
so the step counts shown for iteration 2+ are wrong (they include all
prior iterations' steps).

Confirmed against goal `373b1d0629754b01a6796921fa821021`:

| Iteration | Per-iteration steps (from events) | `iterations.steps` in DB | Cumulative check |
|---|---|---|---|
| 1 | 47 | 47 | 47 (matches) |
| 2 | 44 | 91 | 47 + 44 = 91 |
| 3 | 27 | 118 | 91 + 27 = 118 |

The events table resets `step` to 1 each iteration (per-iteration), but
`iterations.steps` accumulates. Summing the UI's per-iteration step
counts therefore does not line up with the displayed totals.

## Root cause

The step counter is run-wide and never reset between iterations:

1. `ralphman/loop/state.py` — `_RunState.steps: int = 0` is initialized
   once when the run state is created.
2. `ralphman/loop/steps.py` — inside the per-iteration step loop, every
   step does `state.steps += 1`, incrementing the shared run-wide
   counter. (The loop variable `step` from
   `for step in range(1, max_steps + 1)` resets each iteration, but
   `state.steps` does not.)
3. `ralphman/loop/engine.py` — at iteration end, the engine calls
   `iteration_finish(..., steps=state.steps, ...)`, passing the
   **cumulative** total.
4. `ralphman/loop/sinks.py` — `SqliteEventSink.iteration_finish` just
   stores whatever value it is given (INSERT OR REPLACE / UPDATE with
   COALESCE); it does not accumulate. The accumulation happens in the
   caller.
5. `ralphman/agent/runner.py` — the agent runner has the same pattern
   (passes `state.steps` to its iteration-finish sink). Check whether
   it shares the same state object or has its own counter, and fix
   both if both are affected.

Note: `state.iteration_tokens` IS reset per iteration (in
`ralphman/loop/engine.py`, alongside the iteration setup), which shows
the per-iteration reset pattern already exists — `state.steps` was
simply missed.

## Fix

Reset `state.steps = 0` at the start of each iteration, next to the
existing `state.iteration_tokens = None` reset in
`ralphman/loop/engine.py`, so `iteration_finish` records the
per-iteration count.

**Before changing this, check for dependencies on the cumulative
value.** Search for all readers of `state.steps` (and of the
`iterations.steps` column) and confirm none rely on it being a
run-wide total — e.g. stuck-detection, step-limit enforcement, or
progress reporting might read it expecting cumulative semantics. If a
reader needs the cumulative total, give it a separate counter (or
compute it as a sum of per-iteration values) rather than keeping the
column cumulative.

Apply the same fix to `ralphman/agent/runner.py` if it has the same
cumulative-counter bug.

## Tests

- Add a test that runs a goal loop for multiple iterations with a
  known number of steps per iteration and asserts each
  `iterations.steps` value equals that iteration's step count (not the
  running total).
- Update any existing test that asserts on `iterations.steps` if it
  was written against the cumulative behavior.
- If `ralphman/agent/runner.py` is fixed, cover it too.

## Constraints

- This is a data-semantics fix. Decide explicitly whether
  `iterations.steps` means "steps in this iteration" (the fix above)
  or "cumulative steps" (in which case the UI must be relabeled and
  the events table remains the per-iteration source of truth). The
  column name, the UI's per-iteration display, and the events table's
  per-iteration `step` all point to per-iteration being the intended
  meaning — but confirm before changing.
- Do not break stuck-detection or step-limit logic that may read the
  counter.
- Run the full test suite before completing.

## Verification

- Run a multi-iteration goal loop and confirm the `iterations` table
  shows per-iteration step counts that sum to the total event count.
- Confirm the UI's per-iteration step counts now line up when summed.
- Confirm stuck-detection and step-limit behavior are unchanged.

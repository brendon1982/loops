# Goal 34 — Review test_coordinator_scheduling and identify the race

## Objective

Reproduce and diagnose the intermittent failure of
`ralphman/tests/test_coordinator_scheduling` under full-suite parallel
load (observed 2026-12-13: 1 failure in `run_tests.py`; passes in
isolation; passes on suite re-run).

## Steps

1. Run the full suite (`python run_tests.py`) until the failure
   reproduces, and capture the failing test name and traceback. If it
   does not reproduce within a few runs, run the module under
   artificial load (e.g. alongside the full suite, or with CPU
   contention) to force it.
2. Review the failing test and the coordinator scheduling code it
   exercises. Look for the timing gate that observes the wrong signal
   under load — the same failure family as the
   `test_consumer_shutdown_pipeline` race: thread joins with bounded
   timeouts, cursor/ack ordering, polling intervals, shared module
   state, or `wait_for` predicates that can expire before the observed
   condition is set.
3. Identify the precise race: which thread/gate, what ordering
   assumption breaks under load, and why isolation hides it.

## Known observations (from a prior investigation)

- Failing test: `SchedulerIntegrationTest::test_failed_goal_halts_queue_until_flag_clears`
  (`test_coordinator_scheduling.py`, ~line 206): the final
  `wait_for(lambda: store.get_card(card2["id"])["column"] == "done")`
  returns False — card2 never reaches `done` within the default 5s
  window.
- Observed flake rate ~15% under 32-worker parallel load (~3 failures
  in ~20 full-suite runs); passes 5/5 in isolation.
- Suspected chain: after `move_card(card1, "todo")` the halt lifts only
  when the coordinator's housekeeping thread runs `refresh_attention()`
  (test base injects `refresh_interval=0.02`), then the scheduler
  (poll 0.01) picks card2, runs the fake loop, and moves it to done.
  Under heavy CPU contention the chain of thread handoffs can exceed
  the `wait_for` window.
- A prior loop widened the timeout to 15s as a stopgap. That is NOT an
  acceptable fix (see the fix goal): it narrows the window without
  closing the race.

## Before reproducing: revert the widened timeout

The stopgap change (`wait_for(..., timeout=15)` in
`test_failed_goal_halts_queue_until_flag_clears`) is still in the tree.
**Revert it back to the default window before running any reproduction
attempts.** Reproducing against the widened timeout would measure the
stopgap's flake rate, not the real race — and a "pass" under the 15s
window would be misleading evidence that the race is closed. The revert
is a mechanical undo of the stopgap edit (restore the default
`wait_for` window and drop its explanatory comment); it is the only
code change permitted in this diagnosis-only goal.

## Deliverable

A written diagnosis in PROGRESS.md (or a comment on this card) naming
the race and the fix approach. No code changes in this goal —
diagnosis only.

## Constraints

- Do not weaken, skip, or delete any test. Follow AGENTS.md.

## Depends on

Nothing — this is the first goal of the feature.

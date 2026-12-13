# Goal 35 — Fix the test_coordinator_scheduling race

## Objective

Fix the race identified by the review goal (Goal 34) so
`ralphman/tests/test_coordinator_scheduling` is deterministic under
full-suite parallel load.

## Requirements

- **Event-driven synchronization gates, not sleeps.** The gate must
  observe the actual condition the test depends on (thread completion,
  ack landing, state transition), not a proxy that can flip early
  under load.
- Pure test fix unless the diagnosis proves a production bug; if a
  production change is needed, justify it in the commit message.
- Never weaken, skip, or delete a test or assertion. The same
  assertions must hold.
- Follow AGENTS.md: no goal/file numbers in comments, full suite must
  pass before completing.

## Explicitly not acceptable

- **Widening a timeout** (e.g. `wait_for(..., timeout=15)`) is not a
  fix. A prior loop landed exactly that as a stopgap; it lowers the
  flake probability but does not close the race, and it violates the
  event-driven-gates requirement above.
- **Revert the widened timeout.** The stopgap change
  (`wait_for(..., timeout=15)` in
  `test_failed_goal_halts_queue_until_flag_clears`) is still in the
  tree. Adjust it back down to the default window as part of this fix —
  the real event-driven gate should make the widened window
  unnecessary. Do not leave the widened timeout in place alongside the
  proper fix.

## Depends on

Goal 34 — Review test_coordinator_scheduling and identify the race.

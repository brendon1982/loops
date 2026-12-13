# Progress — Goal 35 (fix the test_coordinator_scheduling race)

## Iteration 4 — complete; verified and committed

All Goal 35 work is in the tree and verified:

1. **Race fix (event-driven gate, no sleeps, no widened timeout):**
   - Atomic failure lifecycle: `move_card(..., flag_feature_attention=...)`
     sets the halt flag in the same transaction as the move to
     `failed` (`ralphman/board/cards.py`, `scheduler_lifecycle.apply_result`).
   - Consistent pick snapshot (`todo_pick_snapshot`) + `queue_blocked`
     hook consulted with the snapshot, so the pick never observes
     mixed instants.
   - Test gate in `test_failed_goal_halts_queue_until_flag_clears`
     waits on `halt_observed.wait(5.0)` — a real event set when the
     scheduler observes the halt on a pick. The widened-timeout
     stopgap was reverted (commit cd12b96); the default window holds.
2. **Rollup tests:** `FailureFlagTest` drives failure through the
   atomic path; `Coordinator.on_card_failed` restored as a diagnostic
   probe (logs a warning when the feature vanished; no control-flow
   change).
3. **scheduler.py split (mechanical, no behavior change):**
   `scheduler_lifecycle.py` now holds `set_card_fields`,
   `stamp_inflight_card`, `apply_result`, `run_in_worker`,
   `notify_done`, `notify_failed`, `FailedResult`; `scheduler.py`
   delegates via thin wrappers and re-exports the moved names.
   `scheduler.py` is 465 lines, `scheduler_lifecycle.py` 220 — both
   under the 500-line limit.

### Verification (this iteration)

- Narrow tests: `test_coordinator_rollup`, `test_coordinator_scheduling`,
  `test_scheduler`, `test_scheduler_crash_stamp`, `test_scheduler_health`,
  `test_subsystem_crash_logging`, `test_board_cards`,
  `test_file_size_guardrail` → 114 tests OK.
- Race repro: `investigations/repro_halt_race.py --runs 30 --load 16`
  → 30 runs, 0 failures.
- Full suite: `python run_tests_parallel.py` → 2254 tests, 0 failures
  (VERDICT: PASS).

Goal achieved; committed.
# Progress

## End-of-iteration phase COMPLETE fix (done)

Problem: during the end-of-iteration progress phase, the agent was instructed
to output `<promise>COMPLETE</promise>` after updating PROGRESS.md. That
promise was treated as goal completion by `run_iteration`, ending the whole
loop instead of just finishing the iteration.

Fix (both suggested approaches applied):
- `ralph.py` `progress_message()`: the phase instruction now tells the model
  to reply with a short plain-text summary and explicitly forbids emitting
  `<promise>COMPLETE</promise>` / `<promise>BLOCKED</promise>` in the phase.
- `ralph.py` `run_iteration()`: defense in depth — if a COMPLETE or BLOCKED
  promise arrives while `progress_phase` is active, it is ignored (logged as
  `complete_ignored` / `blocked_ignored` events) and the iteration continues
  to the step limit instead of returning. Promises during the work phase
  still end the loop as before.

Tests (`test_ralph.py`):
- `ProgressPhasePromiseTests`: COMPLETE in phase ignored, BLOCKED in phase
  ignored, COMPLETE in work phase still ends the loop.
- `test_progress_message_forbids_promise_markers`: instruction text check.

Verification: `python -m unittest test_ralph` — 21 tests, all pass.
`python -m unittest test_ralph_feeder` — pass.

Next step: none; goal achieved.
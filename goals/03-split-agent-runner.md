# Split agent/runner.py before the progress-phase change

`ralphman/agent/runner.py` is at 478 lines and the progress-phase work
will push it well past the 500-line limit. Do a mechanical pure refactor
FIRST so the feature work lands on a split file.

## Split proposal (mechanical, no behavior change)

- Move `_run_iteration` and `_execute_calls` (plus their private helpers)
  into a new module, e.g. `ralphman/agent/steps.py`, mirroring the loop
  package's `engine.py` / `steps.py` separation.
- Keep `run_agent`, `_AgentState`, `AgentResult`, `_build_system_prompt`,
  `_make_default_chat`, `_stopped` in `runner.py`.
- Re-export any moved names from `runner.py` so existing imports (and
  tests) keep working — no API changes.

## Discipline

Pure-refactor discipline applies in full: no behavior changes, no API
changes, test count unchanged, full suite green before completing. Do not
trim comments to squeeze under the limit; do the real split.

## Dependencies

None — independent. Must land before the end-of-iteration progress phase
goal (which adds substantial code to the runner's iteration logic).
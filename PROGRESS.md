# Goal 17 — Progress record: round-aware consolidation + condensation

## Decisions (iteration 1)

- **Consolidation view**: consolidation keeps the concatenated view
  (`round=None`) — after condensation that view *is* the round-aware
  view: a short `## History` summary of the condensed older rounds
  plus the latest round verbatim. No change to `_consolidation_goal_text`
  or the consolidation call was needed; the bound comes from
  condensation, not from a different read.
- **Condensation**: mechanical (coordinator-enforced, no agent call),
  per the goal's preference. Runs in `_execute_round` after the review
  steps finish and before consolidation.
- **Threshold**: module constant `CONDENSE_THRESHOLD = 10000`
  (PROMPT_LIMIT / 2) in `ralphman/coordinator/pipeline.py`.
- **Round deletion**: allowed. New store API: `delete_round(n)`
  (deletes the row; missing row is a no-op) and `list_rounds()`
  (ascending `[(round, length)]` for cheap threshold checks).
  `_mutate` gained a `delete` flag. Documented in the store docstrings.

## Changes

- `ralphman/loop/progress_store.py`: `list_rounds`, `delete_round`,
  `_mutate(delete=...)`; docstrings updated.
- `ralphman/coordinator/pipeline.py`: `CONDENSE_THRESHOLD` constant;
  `_condense_progress(progress_store, round_number)` — when the
  concatenated record exceeds the threshold, older rounds are replaced
  by a one-line `## History` summary (written into the oldest old
  round's row) and the remaining old rows deleted; latest round
  verbatim; degrades silently on error. Wired into `_execute_round`
  before consolidation.
- Tests:
  - `ralphman/loop/tests/test_progress_store.py`: `delete_round`
    (single + missing round), `list_rounds` (populated + empty).
  - `ralphman/tests/test_coordinator_progress_record.py`:
    `CondensationTest` — oversized record condensed (latest round
    verbatim, `## History` names the deleted rounds, rows deleted,
    consolidation call carries no round and the same record path);
    boundary test — a record under the threshold is untouched.
- Guardrail cleanup: removed pre-existing `goal 16`/`goal 17`
  references from comments/docstrings in `agent/runner.py`,
  `agent/steps.py`, `agent/tests/test_runner_progress.py` (the
  repo-wide comment-reference guardrail was failing on HEAD).

## Verification

- `python -m unittest ralphman.loop.tests.test_progress_store` — OK (31).
- `python -m unittest ralphman.tests.test_coordinator_progress_record` — OK (3).
- `python run_tests.py` — VERDICT: PASS (161 modules, 2044 tests, 0 failures).

## Status

COMPLETE — implementation, tests, and full suite green.

## Next step

Commit all workspace changes with a concise message (e.g. "Goal 17:
round-aware consolidation + coordinator-enforced condensation"), then
output the completion marker. Note: the workspace also carries the
feeder's GOAL.md swap and the deleted `goals/17-*.md` card — include
them in the commit as the goal-completion bookkeeping.
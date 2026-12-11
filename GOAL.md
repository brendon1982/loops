# Goal 24: Coordinator must not complete a feature when the pipeline failed

A feature reached `complete` even though its only pipeline run had
failed. Observed on feature "Hello world file feature": pipeline round 1
failed at 20:49:10 (`step architecture: failed`), yet the feature moved
`reviewing -> complete` at 20:50:00.

## Root cause

In `ralphman/coordinator.py`:

- `_execute_round` returns `"failed"` when a review step or the
  consolidation errors, and records the failed run — but it never
  changes the feature status on that path.
- `_run_pipeline_locked` discards the returned outcome entirely; the
  only status transitions live inside `_execute_round` (`clean` →
  `complete`, `findings` → `running`, `cap` → `attention`).
- The feature therefore sits in `reviewing` after a failed run, and any
  later rollup re-evaluation (the housekeeping thread / a re-fired
  `on_card_done` rollup, or a manual status change) can complete it
  without anything ever checking that a pipeline run succeeded.

## Required behaviour

1. A feature may only move to `complete` when its latest pipeline run
   finished with status `complete` (outcome `clean`, or `findings`
   whose proposals have been materialized and re-reviewed).
2. When a pipeline run fails, the feature must go to `attention` with
   `needs_attention=1` and an explanatory note (reuse the existing
   `_note_attention` machinery), and must never be completed.
3. Guard the completion path itself: before `set_feature_status(fid,
   "complete")`, verify the latest run's status; and make the rollup /
   `refresh_attention` paths refuse to complete a feature whose latest
   pipeline run is `failed` or still `running`.
4. `stopped` runs (user stop) should follow the same rule as `failed`
   (attention, not complete).

## Tests

- Coordinator test: a pipeline whose step fails leaves the feature in
  `attention` (not `complete`, not `reviewing`), with a note.
- Coordinator test: a clean run still completes the feature; a findings
  run still returns it to `running`.
- Regression test reproducing the observed sequence (failed run, then
  rollup re-evaluation) must not complete the feature.
- Run the full suite (`python run_tests.py`) — all suites must pass.

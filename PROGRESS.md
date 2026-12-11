# Progress — Goal 24: Coordinator must not complete a feature when the pipeline failed

## Done this iteration

- **`ralphman/coordinator.py`**
  - `set_feature_status` now guards completion: moving a feature to
    `complete` raises `ValueError` when its latest pipeline run is
    `failed`, `stopped`, or still `running` (new `_latest_run` helper).
  - `_execute_round`: a failed **or stopped** review step / consolidation
    now records the run as `failed`/`stopped` and sends the feature to
    `attention` with `needs_attention=1` and an explanatory note via the
    existing `_note_attention` machinery (new `_flag_failed_run` helper).
    Previously the feature was left in `reviewing` with no status change.
  - `refresh_attention`: the flag is no longer cleared while the latest
    pipeline run is `failed`/`stopped`/`running`, even when no goal card
    is `failed`.
- **`ralphman/board_api.py`**
  - New `_guard_completion(store, feature_id)` helper; both
    `update_feature` (PUT path) and `move_feature` refuse a move to
    `complete` when the latest pipeline run is `failed`/`stopped`/`running`
    (ValueError → 400). Features with no pipeline runs are unaffected.
- **`ralphman/tests/test_coordinator.py`**
  - Updated `test_step_failure_fails_the_run` (feature now lands in
    `attention` with flag + note, not `reviewing`).
  - New tests: `test_stopped_step_sends_feature_to_attention`,
    `test_failed_run_then_rollup_reevaluation_does_not_complete`
    (regression for the observed sequence), and
    `test_refresh_attention_keeps_flag_after_failed_run`.
  - Existing clean-run-completes and findings-return-to-running tests
    still pass unchanged.

## Verified

- `python -m unittest tests.test_coordinator -v` (run from `ralphman/`):
  all 26 tests pass.
- Full suite (`python run_tests.py` from the workspace root): **11/11
  test files passed**, no fallout in `test_features_api.py`,
  `test_board_sse.py`, or `test_coordinator_api.py`.

## Next step

- Goal complete. Commit and finish.
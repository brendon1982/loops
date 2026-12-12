# Progress

## Done

1. **Log record added** (`ralphman/coordinator/publishing.py`):
   - Added `import logging` and `logger = logging.getLogger("ralphman.coordinator")`
     (the logger name the sibling modules `core.py` / `feature_state.py` already use).
   - `publish_reviewable`: kept the swallow and control flow; added
     `logger.warning(..., exc_info=True)` naming the feature id and card id.
   - `publish_pipeline`: added `logger.debug(..., exc_info=True)` naming the
     feature id and event type (deliberate best-effort fallback → debug per AGENTS.md).
   - `publish_interrupted` (same bare-swallow pattern in the module): added a
     debug record naming the feature id.
2. **Docstring corrected**: `publish_reviewable` no longer claims the
   housekeeping sweep / crash recovery let the user re-trigger the round.
   It now states plainly that a failed publish strands the feature in
   `reviewing` with no pipeline queued, that the failure is logged at
   warning level, and that re-triggering is a deliberate operator action
   (the `feature_rerun_pipeline` chat tool, once it exists) — never
   automatic. Sibling docstrings did not repeat the false claim.
3. **Tests** (`ralphman/tests/test_coordinator_publishing.py`, new, 115 lines):
   - `test_publish_reviewable_logs_warning_on_failure` — breaks the durable
     publish (throwaway log whose `publish` raises), asserts no raise and a
     WARNING record on `ralphman.coordinator` mentioning the feature id.
   - `test_publish_pipeline_logs_debug_on_failure` /
     `test_publish_event_row_logs_debug_on_failure` — same for the sibling
     helpers at DEBUG level.
   - The break covers every `events_log` module twin (package-qualified vs
     top-level) and both `board_api` shapes (package vs flat module), so the
     test passes under both the sequential and parallel runner conventions.

## Verification

- `python -m unittest tests.test_coordinator_publishing` (from `ralphman/`): OK
- `python -m unittest discover -s ralphman/tests -t ralphman/tests -p test_coordinator_publishing.py` (parallel-runner convention): OK
- Existing coordinator tests (recovery/rollup/api/scheduling): 39 tests OK
- Full suite `python run_tests_parallel.py`: PASS — 156 modules, 1983 tests, 0 failures
- File sizes: publishing.py 125 lines, test file 115 lines (both < 500)

## Notes

- No changes to recovery, housekeeping, or re-trigger logic — logging and
  documentation only, per the goal constraints.
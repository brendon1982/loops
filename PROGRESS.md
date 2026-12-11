# Goal 32 progress

## Iteration 4 — COMPLETE

### Design decisions (settled, documented in code)

1. **Consumer topology: dedicated pipeline-consumer thread**
   (`ralphman/pipeline_consumer.py`, class `PipelineConsumer`).
   Pipelines are long-running; they must not block watch notification
   delivery. Own cursor `pipeline-consumer` on the durable log.
2. **Ordering: queue, no coalescing.** The consumer processes events
   strictly one at a time; `_pipeline_lock` (blocking acquire in
   `run_pipeline`) is the backstop. A second `feature.reviewable` for
   the same feature queues behind the first run and is a no-op unless
   the feature is `reviewing` again.
3. **Handoff**: `Coordinator.on_card_done` publishes
   `feature.reviewable` (channel + type `feature.reviewable`, payload
   `{type, featureId, cardId}`) via `events_log.publish` and returns
   immediately. The inline invariant docstrings are removed/rewritten.
4. **Failure semantics unchanged** (goal 24 path untouched); replay is
   goal 33.

### Changes

- `ralphman/events_log.py`: `FEATURE_REVIEWABLE_TOPIC` constant +
  topic-taxonomy doc.
- `ralphman/coordinator.py`: `on_card_done` publishes the handoff event
  (`_publish_reviewable`, best-effort); docstrings updated.
- `ralphman/pipeline_consumer.py` (NEW): `PipelineConsumer` with
  start/stop/is_running/consume_once, poll loop, per-event ack after
  run, `run_fn` test seam.
- `ralphman/paths.py`: `pipeline_consumer` slot; `configure()` stops it.
- `ralphman/scheduler_service.py`: `get_pipeline_consumer()`,
  `_start_pipeline_consumer()`; started in `system_start`, stopped in
  `system_stop`.
- `ralphman/server.py` main: starts the consumer at boot.
- `ralphman/processes.py` `_shutdown_all_once`: stops the consumer
  before the coordinator.
- `ralphman/tests/test_coordinator.py`: converted rollup/findings/
  consolidation/step-failure/stopped/reevaluation/scheduler-integration
  tests to the async handoff (start consumer + `wait_for`); fixed
  races by waiting on terminal feature state (`attention` status /
  `[attention]` note) rather than run-row status (the run row flips to
  `failed`/`stopped` before the attention transition commits).
  Added `HandoffTest`:
  - `test_rollup_publishes_reviewable_and_consumer_runs_pipeline`:
    rollup publishes the event and returns without running the
    pipeline; the consumer thread (named `ralphman-pipeline-consumer`,
    not the caller's thread) runs it; the event is acked.
  - `test_two_rollups_for_same_feature_never_run_concurrently`: two
    events for the same feature never overlap (max concurrent count
    stays 1); the second run is a no-op.

### Verification

- `python -m unittest tests.test_coordinator` — 28 tests OK.
- `python -m unittest tests.test_coordinator_api tests.test_scheduler_service` — OK.
- `python run_tests.py` (full suite) — exit 0, all modules PASS,
  12/12 JS test files passed.

### Next step

None — goal 32 is complete and committed locally
(`da99cc6 Goal 32: scheduler-to-coordinator handoff via the durable
queue`). The next iteration should move on to the following goal.
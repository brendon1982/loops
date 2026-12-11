# Goal 32: Scheduler-to-coordinator handoff via the durable queue

`Coordinator.on_card_done` currently calls `run_pipeline` **inline on
the scheduler thread**, guarded by a fragile invariant documented in
its own docstring: "the single-worker constraint holds because no goal
loop is in flight at that moment." That coupling is exactly the kind
of implicit ordering a durable queue removes.

## Scope

1. The scheduler publishes a `feature.reviewable` event on the
   durable queue (Goal 27) when the rollup condition is met (all of a
   feature's cards done, feature `running` -> `reviewing`), instead
   of calling `run_pipeline` inline.
2. A pipeline consumer picks up `feature.reviewable` events and runs
   the pipeline off the scheduler thread. The coordinator's existing
   `_pipeline_lock` and `is_running` guards stay as they are.
3. Remove or relax the inline-call invariant: the scheduler thread
   returns immediately after publishing; the pipeline owns its own
   thread.
4. Failure semantics: a pipeline run that fails still follows Goal
   24 (feature -> `attention` + note). A consumer crash mid-run is
   recoverable via Goal 33's replay — this goal does not need to
   solve that, only stop depending on the scheduler thread staying
   free.

## Key decisions to settle in this goal

- Consumer topology: a dedicated pipeline-consumer thread vs reusing
  the watch dispatcher's consumer (Goal 29). Recommendation: separate
  consumer — pipelines are long-running and must not block
  notification delivery.
- Ordering: one pipeline run per feature at a time (the existing
  `_pipeline_lock` already enforces this); events for the same
  feature while a run is in flight are coalesced or queued — decide
  and document.

## Explicitly out of scope

- Replay/recovery of interrupted runs (Goal 33).
- Watch notification delivery (Goals 29/30).

## Tests

- Handoff test: a card reaching `done` that completes the rollup
  publishes `feature.reviewable`; the scheduler thread does not run
  the pipeline; the consumer runs it.
- Concurrency test: two rollups for the same feature do not produce
  two concurrent runs (lock or coalescing per the decision).
- Regression test: the existing coordinator tests for rollup ->
  reviewing -> pipeline still pass with the new handoff.
- Run the full suite (`python run_tests.py`) — all suites must pass.

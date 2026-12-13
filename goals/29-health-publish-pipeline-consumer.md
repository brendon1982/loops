# Goal 29 — Health publishing: pipeline_consumer

## Objective

Wire the pipeline consumer as a health publisher on the health bus
(goal 25), following the vertical-slice template established by goal 28
(chat_consumer).

## Design

- Give `PipelineConsumer` (`ralphman/pipeline_consumer.py`) a
  `HealthPublisher` and publish a heartbeat on each work pass. If goal
  28 put the heartbeat in the shared `ThreadedService` base, this goal
  only supplies the pipeline consumer's per-subsystem `data` hook.
- **Status**: `healthy` on a normal pass; `degraded` if a pass raises
  or the consumer is falling behind.
- **Arbitrary data** to publish:
  - `cursor` — current cursor
  - `latest_seq` — log's latest seq
  - `lag` — computed lag
  - `last_processed_seq` — last event processed
  - `current_feature_id` / `current_run_id` — if a pipeline run is in
    flight, surface which feature/run is being processed (useful for
    triage; the coordinator tracks these)
  - any other cheap, useful counters
- **Heartbeat cadence**: same consideration as goal 28 — a pipeline run
  can be long (agent subprocess), so ensure a long run is not mistaken
  for a wedge. Coordinate the staleness threshold (goal 26) with the
  expected max pass duration.

## Scope boundaries

- Wire the pipeline consumer only.
- Do not wire the other consumers.
- Do not modify the aggregator or endpoint.

## Tests

- The consumer publishes a heartbeat with the expected data keys on a
  work pass.
- Follow the existing consumer test pattern (inject fakes at every
  external boundary per AGENTS.md).

## Constraints

- No behavior change to pipeline processing — publishing is additive.
- Full suite must pass before completing.
- No goal/file numbers in comments (AGENTS.md).
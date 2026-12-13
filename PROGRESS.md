# Progress — Goal 29 (pipeline consumer health publishing)

## Done

- `ralphman/pipeline_consumer.py`:
  - `PipelineConsumer.__init__` accepts `health_bus` and passes it to
    the shared `ThreadedService` base (goal 28 put the per-pass
    heartbeat publish in the base loop, so only the data hook was
    needed here).
  - Health bookkeeping counters: `_last_feature_id`,
    `_last_processed_seq` (set in `_handle_event` on HANDLED),
    `_last_pass_acked` (set in `consume_once`).
  - `_health_data()` override publishes: `cursor`, `latest_seq`,
    `lag`, `last_feature_id`, `last_processed_seq`, `jobs_acked`,
    `current_feature_id`, `current_run_id` (read from the coordinator
    via getattr; degrades to None). Log lookups degrade to None fields
    on failure (debug-logged).
- `ralphman/scheduler_service/services.py`: `get_pipeline_consumer()`
  now builds the health aggregator and wires `paths.health_bus` into
  the consumer (same pattern as `get_chat_consumer()`).
- New test module `ralphman/tests/test_pipeline_consumer_health.py`
  (8 tests): expected data keys on a work pass, in-flight run
  surfacing, empty pass, backlog lag, degraded publish with error
  detail, no-bus no-op, broken-bus isolation, lookup-failure
  degradation. Fakes injected at every external boundary; network
  guard installed.

## Cadence note

A long pipeline run (agent subprocess) means the heartbeat simply
pauses for the run's duration; the aggregator's default staleness
threshold is 120s with per-subsystem overrides available, so a
pipeline-consumer override can be configured where runs are expected
to exceed it. No aggregator/endpoint changes (out of scope).

## Verification

- `python run_tests.py` — full suite PASS (183 modules, 2211 tests,
  0 failures; js 20 files, 0 failed).

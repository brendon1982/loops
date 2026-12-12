# Progress

## Goal: Split ralphman/tests/test_consumer_shutdown.py — DONE

`ralphman/tests/test_consumer_shutdown.py` (712 lines) was split into
per-area test modules plus a shared helper module, all under 500 lines:

- `ralphman/tests/consumer_shutdown_helpers.py` (192 lines) — shared
  fixtures: the module aliases (`coord_events_log`,
  `pipeline_events_log`, `dispatcher_events_log`,
  `chat_consumer_classifier`, `chat_consumer_events_log`),
  `_PATH_ATTRS`, `_wait_until`, and the `ConsumerShutdownTestBase`
  test base class (setUp/tearDown wiring of the event log, chat
  store, dispatcher, coordinator, pipeline consumer and chat
  consumer, plus the `make_chat`/`make_card`/`make_feature`/
  `subscribe`/`subscription`/`wait_for` helpers).
- `ralphman/tests/test_consumer_shutdown_dispatcher.py` (115 lines) —
  `DispatcherDrainTest`: shutdown with a pending notification leaves
  a recoverable subscription; in-flight delivery exits bounded.
- `ralphman/tests/test_consumer_shutdown_pipeline.py` (237 lines) —
  `PipelineCancelTest` (shutdown cancels the in-flight agent run,
  kills the subprocess, leaves the run `running` for recovery) and
  `ClassificationDrainTest` (mid-flight classification stays
  retryable; queued job leaves the event un-acked).
- `ralphman/tests/test_consumer_shutdown_paths.py` (267 lines) —
  `OrderingTest` (consumers drain before the stores close),
  `IdempotencyTest` (`shutdown_all()` twice drains each consumer
  exactly once) and `IntegrationShutdownTest` (full shutdown with all
  consumers active exits cleanly within budget).

The original `ralphman/tests/test_consumer_shutdown.py` was deleted.
Test names, class names and assertions are unchanged (pure refactor).

Verification:

- `python -m unittest discover -s tests -t tests -p "test_consumer_shutdown_*.py"`
  (from `ralphman/`): 8 tests, all pass — same count as the original
  file's baseline run.
- `python -m unittest tests.test_file_size_guardrail`: both tests
  pass; `ralphman/tests/test_consumer_shutdown.py` was removed from
  the ALLOWLIST (the stale-entry check confirms no dangling entries).
- Full `ralphman/` suite: 804 tests, one failure
  (`test_coordinator_recovery.PipelineEventPublishTest.test_sink_events_publish_on_feature_and_board_channels`)
  — verified pre-existing by stashing all changes and re-running the
  test on the clean tree (it fails there too); unrelated to this
  refactor.

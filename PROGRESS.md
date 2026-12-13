# Progress — Goal 28 (health publishing: chat_consumer)

## Status: COMPLETE — full suite green, ready to commit

## Summary

The chat consumer now publishes heartbeats to the health bus via a
shared-base design:

- `ThreadedService` gained an optional `health_bus`, a `_health_data()`
  hook (default `{}`), and best-effort `_publish_heartbeat()` called
  after every pass in `_run()` — `healthy` on a clean pass, `degraded`
  with error detail when the pass raised. A wedged pass simply stops
  the heartbeats; the aggregator's staleness detection flags it.
- `ChatConsumer` supplies `_health_data()`: `cursor`, `latest_seq`,
  `lag`, `last_message_id`, `last_processed_seq`, `jobs_acked`.
  Lookup failures degrade to `None` fields with a debug log.
- `get_chat_consumer()` wires `paths.health_bus` into the consumer.
- Goals 29–32 only need to pass a bus and override `_health_data()`.

## This iteration

- Fixed the mypy contract-guardrail failure: annotated
  `_last_message_id: str | None` and `_last_processed_seq: int | None`
  in `ChatConsumer.__init__` (mypy inferred `None` from the bare
  assignment).
- `test_consumer_shutdown_dispatcher` failure was a pre-existing
  flake (watch-dispatcher drain thread racing shutdown); it passes on
  re-run and is unrelated to this change.
- Full suite: `python run_tests_parallel.py` → **PASS**, 182 modules,
  2203 tests, 0 failures.

## Notes

- `data/hello_world.txt` is untracked and unrelated to this goal; left
  uncommitted.
- Tests run from repo root as `python -m unittest ralphman.tests.<mod>`.
# Goal 32 — Health publishing: consumer_watchdog (self-monitoring)

## Objective

Wire the consumer watchdog as a health publisher on the health bus
(goal 25), following the vertical-slice template established by goal 28
(chat_consumer). The watchdog monitors the other consumers; this goal
makes the watchdog itself observable.

## Design

- Give `ConsumerWatchdog` (`ralphman/consumer_watchdog.py`) a
  `HealthPublisher` and publish a heartbeat on each watchdog pass
  (every `WATCHDOG_INTERVAL` seconds). If goal 28 put the heartbeat in
  the shared `ThreadedService` base, this goal only supplies the
  watchdog's per-subsystem `data` hook.
- **Status**: `healthy` on a normal pass; `degraded` if a pass raises.
  The watchdog is the safety net — if the watchdog itself wedges, no
  consumer restarts will happen, so its own health matters.
- **Arbitrary data** to publish:
  - `restart_count` — total restarts performed (the existing
    `watchdog_status()` already tracks this — surface it)
  - `last_restart` — timestamp of the last restart, if any
  - `registered_services` — count (or names) of registered services
    being monitored
  - `monitored_lag` — optionally, the max cursor lag observed across
    monitored consumers during the last pass (the watchdog already
    walks the registry; it could compute lag as a side effect)
  - any other cheap, useful counters
- **Heartbeat cadence**: the watchdog runs every `WATCHDOG_INTERVAL`
  (2.0s), so heartbeats are frequent. Coordinate the staleness
  threshold (goal 26) accordingly.

## Note on the existing `watchdog_status()`

`watchdog_status()` (`consumer_watchdog.py:127`) already exists but is
unwired (dead code). This goal can either:
- Replace it with the health-bus publish (preferred — one mechanism), or
- Keep it and also publish to the bus (if other code depends on it —
  check first).
Decide and document the choice in the commit message.

## Scope boundaries

- Wire the watchdog only.
- Do not wire the other consumers.
- Do not modify the aggregator or endpoint.

## Tests

- The watchdog publishes a heartbeat with the expected data keys on a
  pass.
- Follow the existing watchdog test pattern (inject fakes at every
  external boundary per AGENTS.md).

## Constraints

- No behavior change to watchdog logic — publishing is additive.
- Full suite must pass before completing.
- No goal/file numbers in comments (AGENTS.md).
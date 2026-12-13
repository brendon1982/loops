# Goal 30 — Health publishing: watch_dispatcher

## Objective

Wire the watch dispatcher as a health publisher on the health bus
(goal 25), following the vertical-slice template established by goal 28
(chat_consumer).

## Design

- Give `WatchDispatcher` (`ralphman/watch_dispatcher/core.py`) a
  `HealthPublisher` and publish a heartbeat on each work pass. If goal
  28 put the heartbeat in the shared `ThreadedService` base, this goal
  only supplies the watch dispatcher's per-subsystem `data` hook.
- **Status**: `healthy` on a normal pass; `degraded` if a pass raises
  or the dispatcher is falling behind.
- **Arbitrary data** to publish:
  - `cursor` — current cursor
  - `latest_seq` — log's latest seq
  - `lag` — computed lag
  - `last_processed_seq` — last event processed
  - `pending_subscriptions` — count of pending watch subscriptions
    (useful for triage; the dispatcher tracks these)
  - any other cheap, useful counters
- **Heartbeat cadence**: same consideration as goals 28/29 — coordinate
  the staleness threshold (goal 26) with the expected max pass duration.

## Scope boundaries

- Wire the watch dispatcher only.
- Do not wire the other consumers.
- Do not modify the aggregator or endpoint.

## Tests

- The dispatcher publishes a heartbeat with the expected data keys on a
  work pass.
- Follow the existing dispatcher test pattern (inject fakes at every
  external boundary per AGENTS.md).

## Constraints

- No behavior change to watch dispatch — publishing is additive.
- Full suite must pass before completing.
- No goal/file numbers in comments (AGENTS.md).
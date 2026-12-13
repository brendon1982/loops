# Goal 28 — Health publishing: chat_consumer

## Objective

Wire the chat consumer as the first subsystem to publish to the health
bus (goal 25). This is the vertical-slice template: every subsequent
subsystem goal (29+) follows the same shape.

## Why this subsystem first

The chat consumer is the one that exhibited the zombie-thread failure
(cursor frozen at 83665 while the log advanced; 4 duplicate classify
jobs unread; watchdog blind because `is_alive()` passed). Publishing a
heartbeat from it is the direct fix for that blind spot: when the
consumer wedges, heartbeats stop, and the aggregator (goal 26) flags it
as `wedged`.

## Design

- Give `ChatConsumer` (or its `ThreadedService` base, if a shared
  heartbeat is cleaner — see "shared vs per-subsystem" below) a
  `HealthPublisher` and publish a heartbeat on each work pass.
- **Status**: `healthy` on a normal pass. If a pass raises or the
  consumer detects it is falling behind, publish `degraded` with
  detail.
- **Arbitrary data** to publish (informational, displayed by the health
  screen):
  - `cursor` — the consumer's current cursor
  - `latest_seq` — the log's latest seq (lag = latest_seq - cursor)
  - `lag` — the computed lag
  - `last_message_id` / `last_processed_seq` — the last event the
    consumer processed (the user explicitly asked for "last message ID"
    style data)
  - any other cheap, useful counters (e.g. jobs processed this pass)
- **Heartbeat cadence**: publish on every work pass. A consumer that
  legitimately runs a long pass should still heartbeat — consider
  publishing a heartbeat *before* the long work and *after*, or a
  separate lightweight cadence, so a long pass is not mistaken for a
  wedge. Coordinate the staleness threshold (goal 26) with the
  consumer's expected max pass duration.

## Shared vs per-subsystem heartbeat

The five `ThreadedService` consumers (chat, pipeline, watch dispatcher,
log exporter, watchdog) share the `ThreadedService._run()` loop.
Consider putting the heartbeat publish in the shared base
(`threaded_service.py`) so all five get it for free, with each
subclass supplying its own `data` via an overridable hook (e.g.
`_health_data()`). If that is the cleaner design, do it here for the
chat consumer's data and note that goals 29–32 then only need to supply
their per-subsystem `data` hook. Decide and document the choice in the
commit message.

## Scope boundaries

- Wire the chat consumer only (plus the shared-base decision above).
- Do not wire the other consumers (goals 29–32).
- Do not modify the aggregator or endpoint (goal 26).

## Tests

- The consumer publishes a heartbeat with the expected data keys on a
  work pass.
- A wedged/slow consumer (simulated) results in stale heartbeats that
  the aggregator would flag (integration with goal 26 if available,
  otherwise assert the publish cadence).
- Follow the existing consumer test pattern (inject fakes at every
  external boundary per AGENTS.md).

## Constraints

- No behavior change to classification logic — publishing is additive.
- Full suite must pass before completing.
- No goal/file numbers in comments (AGENTS.md).
# Goal 33 — Health publishing: scheduler and coordinator (raw-thread services)

## Objective

Wire the scheduler and coordinator as health publishers on the health
bus (goal 25). These are the two background services that run on raw
`threading.Thread` objects and are **not** in the consumer watchdog
registry — a gap this goal also closes by making them observable.

## Why these are different

The five consumers (goals 28–32) are `ThreadedService` subclasses and
share the watchdog registry + (likely) the shared heartbeat base. The
scheduler (`ralphman/scheduler.py`) and coordinator
(`ralphman/coordinator/core.py`) run on raw `threading.Thread` objects
with their own `_run` loops and `is_running` properties. They are not
covered by the consumer watchdog at all, so a wedge in either is
currently invisible. This goal brings them into the health bus.

## Design

### Scheduler (`ralphman/scheduler.py`)

- Give `Scheduler` a `HealthPublisher` and publish a heartbeat on each
  scheduler loop pass.
- **Status**: `healthy` on a normal pass; `degraded` if a pass raises
  or the scheduler is falling behind.
- **Arbitrary data** to publish:
  - `is_running` — whether the scheduler thread is alive
  - `current_card_id` — the card currently being worked (if any)
  - `last_processed_seq` / `cursor` — if the scheduler reads from a
    queue, surface its position
  - `loop_worker_alive` — whether the per-iteration loop worker thread
    (`scheduler.py:388`) is alive (a wedged loop worker is a distinct
    failure from a wedged scheduler)
  - any other cheap, useful counters
- Note: the scheduler spawns per-iteration loop worker threads. Decide
  whether to also publish health for those (they are short-lived per
  iteration) or just surface their liveness as data on the scheduler's
  report. Document the choice.

### Coordinator (`ralphman/coordinator/core.py`)

- Give `Coordinator` a `HealthPublisher` and publish a heartbeat on
  each housekeeping pass.
- **Status**: `healthy` on a normal pass; `degraded` if a pass raises.
- **Arbitrary data** to publish:
  - `is_running` — whether the coordinator thread is alive
  - `current_feature_id` / `current_run_id` — the feature/run in
    flight (if any)
  - `refresh_interval` — the configured interval
  - any other cheap, useful counters

### Watchdog registry gap

These two services are not in the consumer watchdog registry
(`consumer_watchdog.register_service`). Decide whether to:
- Register them with the watchdog too (so a *dead* scheduler/coordinator
  thread gets restarted, not just flagged), or
- Leave them health-bus-only (flagged but not auto-restarted).
The health bus makes them *visible*; the watchdog would make them
*recoverable*. Document the decision. If registering them with the
watchdog is in scope, note that the watchdog's restart logic assumes
`ThreadedService` semantics — verify compatibility before wiring.

## Scope boundaries

- Wire the scheduler and coordinator only.
- Do not wire the other consumers (goals 28–32).
- Do not modify the aggregator or endpoint.

## Tests

- Both services publish a heartbeat with the expected data keys on a
  pass.
- Follow the existing scheduler/coordinator test pattern (inject fakes
  at every external boundary per AGENTS.md).

## Constraints

- No behavior change to scheduling/coordinator logic — publishing is
  additive.
- Full suite must pass before completing.
- No goal/file numbers in comments (AGENTS.md).
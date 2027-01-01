# Health bus — architecture and design decisions

How the server's background services report their liveness, and why
the design looks the way it does. Distilled from `src/ralphman/health/`,
`src/ralphman/scheduler/health.py`, `src/ralphman/coordinator/health.py`, and
the consumer modules.

## The pieces

```
 publisher thread                health package                 reader
 ────────────────                ──────────────                 ──────
 consumer loops ─┐               ┌────────────┐
 scheduler _run ─┼─ publish ───▶ │ HealthBus  │ ── snapshot ──▶ HTTP endpoint
 coordinator _run┘               │ (latest    │                 (UI / agent)
                                 │  report per│
                                 │  subsystem)│
                                 └─────┬──────┘
                                       │ subscribe
                                       ▼
                                 ┌──────────────┐
                                 │ HealthAggre- │  flags a subsystem
                                 │ gator        │  ``wedged`` when its
                                 └──────────────┘  heartbeat goes quiet
```

* **`HealthReport`** (`health/report.py`) — the single payload type:
  subsystem name, status string (`healthy` / `degraded` / `wedged`,
  unknown values pass through), timestamp, and an *arbitrary* `data`
  dict the bus never interprets. Publishers attach whatever triage
  context is cheap for them to read (cursors, counters, in-flight ids).
* **`HealthBus`** (`health/bus.py`) — in-memory publish/subscribe.
  Publishing is non-blocking (the lock is held only to record the
  latest report and copy the subscriber list); subscriber callbacks
  run on their own daemon worker threads, so a slow subscriber never
  holds up a publisher. The bus keeps the latest report per subsystem,
  so a late reader can `snapshot()` without waiting for the next
  publish.
* **`HealthAggregator`** (`health/aggregator.py`) — subscribes to the
  bus and applies staleness: a subsystem whose heartbeat goes quiet
  past its threshold is surfaced as `wedged` regardless of its last
  reported status. Silence is the primary wedge signal — a wedged
  thread stops publishing, and the aggregator notices.

## Publishing discipline (all publishers)

* **Best-effort and additive.** A missing bus is a no-op; a failed
  publish is logged at debug and swallowed. Control flow of the
  publishing service is identical with or without health wiring.
* **Cheap reads only.** The payload is assembled from in-memory
  attributes and locks — never a database query or a network call.
* **Publish after every pass**, so the gap between heartbeats is the
  wedge detector.

## The two raw-thread services: scheduler and coordinator

The five consumers are `ThreadedService` subclasses sharing the
watchdog registry and heartbeat loop. The scheduler
(the `src/ralphman/scheduler` package) and coordinator (`src/ralphman/coordinator/core.py`)
run on raw `threading.Thread` objects with their own loops, so each
publishes from its own loop via a small helper module
(`scheduler/health.py`, `coordinator/health.py`).

Two decisions were settled for these services:

### 1. Per-iteration loop workers are surfaced as data, not published

The scheduler spawns a short-lived worker thread per card run.
Publishing health for those would flood the bus with subsystems that
live for seconds. Instead the scheduler's heartbeat carries
`loop_worker_alive`: a wedged loop worker (the scheduler thread
blocked in `worker.join()`) shows up as a *quiet heartbeat* with
`loop_worker_alive: true`, which the aggregator flags as `wedged`.
That distinguishes "the loop is stuck" from "the scheduler thread is
stuck" without extra subsystems.

### 2. The watchdog registry is deliberately NOT used

The watchdog's restart logic assumes `ThreadedService` semantics (a
`_work_once` pass, a stop event, deregistration on `stop()`). The
scheduler's and coordinator's crash policy is log-and-reraise with
startup recovery (`Scheduler.recover` / `Coordinator.recover`), and
auto-restarting them would change that contract. The health bus makes
a dead or wedged scheduler/coordinator *visible*; keeping them
*non-recoverable* preserves the deliberate death semantics.

## Heartbeat payloads

| Subsystem | Published by | Key data |
|---|---|---|
| `scheduler` | each loop pass | `is_running`, `current_card_id`, `loop_worker_alive`, `cards_completed`, `cards_failed` |
| `coordinator` | each housekeeping pass | `is_running`, `current_feature_id`, `current_run_id`, `refresh_interval`, `passes_completed` |
| consumers | the shared consumer loop | cursor/lag/queue position, in-flight ids, per-consumer counters |

A raising pass publishes `degraded` with the error detail in the
payload; the loop keeps going. The scheduler deliberately does *not*
clear its in-flight marker on a raising pass, so the degraded
heartbeat still names the card that blew up.

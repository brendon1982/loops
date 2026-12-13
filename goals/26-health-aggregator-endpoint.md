# Goal 26 — Health aggregator and /api/health endpoint

## Objective

Build the health aggregator that subscribes to the health bus (goal 25),
keeps an in-memory snapshot of every subsystem's latest report, and
serves it from a new `/api/health` endpoint. The endpoint reads only
from the aggregator's in-memory snapshot — it must never reach into
individual subsystems.

## Design

### The aggregator

A `HealthAggregator` (new module, e.g. `ralphman/health/aggregator.py`):

- Subscribes to the bus (goal 25) and stores the latest `HealthReport`
  per subsystem in memory.
- **Staleness detection**: tracks `published_at` per subsystem. A
  subsystem whose heartbeat has gone stale (no publish within a
  configurable threshold) is surfaced as `wedged` even if its last
  reported status was `healthy`. This is the mechanism that would have
  caught the zombie chat-consumer: the consumer publishes a heartbeat
  each work pass; when it wedges, heartbeats stop, and the aggregator
  flags it.
  - The staleness threshold should be per-subsystem configurable (a
    consumer that legitimately runs a long pass should not be flagged
    prematurely). Provide a sensible default.
- **Overall verdict**: derive an aggregate status (e.g. `healthy` if
  all subsystems healthy, `degraded` if any degraded, `wedged` if any
  wedged) for quick triage.
- Thread-safe: the request thread reads the snapshot while publisher
  threads write. Snapshot reads should be cheap (copy-on-read or a
  lock held only for the swap).

### The endpoint

`GET /api/health` (wire into `ralphman/server.py` `do_GET`, following
the existing endpoint pattern):

- Returns the full snapshot: per-subsystem status, `published_at`, and
  the arbitrary `data` dict, plus the aggregate verdict and the
  aggregator's own staleness flags.
- The response shape should be stable and self-describing so the
  frontend (goal 27) can render arbitrary `data` keys generically
  (e.g. a key-value table per subsystem) without hardcoding each
  subsystem's fields.

### Wiring

- Instantiate the aggregator at server startup (alongside the other
  services in `ralphman/server.py` / `scheduler_service/services.py`).
- The aggregator is itself a long-lived object; it does not need its
  own thread (it reacts to bus publishes and is read on demand).

## Scope boundaries

- **This goal is the aggregator + endpoint only.** It does not wire any
  subsystem as a publisher yet (that is the per-subsystem rollout
  goals, 28+). Until those land, the endpoint will show an empty (or
  aggregator-only) snapshot — that is expected and fine.
- Do not build the frontend (goal 27).

## Tests

- Aggregator: latest-report-per-subsystem; staleness flags a stale
  subsystem as `wedged`; aggregate verdict derivation; thread-safety.
- Endpoint: returns the snapshot; shape includes arbitrary `data` keys;
  empty snapshot is handled gracefully.
- Use the existing API test pattern (the server's test harness).

## Constraints

- The endpoint must not import or call into individual subsystems —
  it reads only the aggregator's in-memory state. This is the core
  design constraint; a test should assert the endpoint module has no
  imports of consumer modules.
- Pure addition — no behavior change to existing code.
- Full suite must pass before completing.
- No goal/file numbers in comments (AGENTS.md).
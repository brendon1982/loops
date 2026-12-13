# Goal 25 — Health bus framework

## Objective

Lay down the in-memory health-publishing bus that every background
subsystem will publish to. This is the foundation the health endpoint
and health screen read from; subsystems never get polled directly by
the endpoint (that was the explicit design constraint — the endpoint
must not "dig into a thousand different areas of the code").

## Design

### The bus

A small in-memory publish/subscribe bus (new module, e.g.
`ralphman/health/bus.py`):

- **Publishers** register a subsystem name and publish a `HealthReport`
  (see below). Publishing is cheap and non-blocking — a publisher must
  never block on a slow subscriber.
- **Subscribers** (the aggregator, goal 26) register a callback and
  receive every published report. The bus keeps the latest report per
  subsystem in memory so a late subscriber can snapshot current state.
- Thread-safe: publishers run on consumer threads, the aggregator runs
  on its own thread / the request thread. Use a lock or a queue; do not
  let a publisher hold the lock while doing work.

### The report model

A `HealthReport` dataclass (or similar) carrying:

- `subsystem: str` — the publisher's name (e.g. `"chat-consumer"`).
- `status: str` — one of `healthy` / `degraded` / `wedged` (extensible;
  the model should not hard-fail on an unknown status, just surface it).
- `published_at: float` — timestamp of the publish.
- `data: dict` — **arbitrary informational payload**. This is the key
  requirement: any publisher can attach whatever data it wants (last
  message id, cursor, lag, last processed seq, counts, etc.) and the
  health endpoint displays it. The bus must not interpret or constrain
  this dict.

### The publisher base

A `HealthPublisher` helper (or mixin) that subsystems use:

- Wraps the bus registration.
- Provides a `publish(status, **data)` convenience that builds a
  `HealthReport` with the current timestamp.
- Optionally a heartbeat helper: `heartbeat(**data)` that publishes
  `healthy` with the given data — subsystems call this on each work
  pass so a silent publisher is detectable (the aggregator can flag a
  subsystem as `wedged` if its heartbeat goes stale — but that
  staleness logic lives in the aggregator, goal 26, not here).

## Scope boundaries

- **This goal is the bus + model + publisher base only.** No endpoint,
  no frontend, no subsystem wiring. Those are separate goals.
- Do not modify any existing consumer yet.
- Keep the module small (AGENTS.md 500-line limit).

## Tests

- Bus: publish/subscribe round-trip; latest-report-per-subsystem
  snapshot; thread-safety (concurrent publishers); a slow subscriber
  does not block a publisher.
- Report model: arbitrary `data` dict survives round-trip; unknown
  status is preserved, not rejected.
- Publisher base: `publish`/`heartbeat` build correct reports with
  timestamps.

## Constraints

- Pure addition — no behavior change to existing code.
- Full suite must pass before completing.
- No goal/file numbers in comments (AGENTS.md).
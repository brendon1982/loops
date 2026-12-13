# Goal 31 — Health publishing: log_exporter

## Objective

Wire the log exporter as a health publisher on the health bus (goal 25),
following the vertical-slice template established by goal 28
(chat_consumer).

## Design

- Give `LogExporter` (`ralphman/log_exporter.py`) a `HealthPublisher`
  and publish a heartbeat on each work pass. If goal 28 put the
  heartbeat in the shared `ThreadedService` base, this goal only
  supplies the log exporter's per-subsystem `data` hook.
- **Status**: `healthy` on a normal pass; `degraded` if a pass raises
  or the exporter is falling behind.
- **Arbitrary data** to publish:
  - `cursor` — current cursor
  - `latest_seq` — log's latest seq
  - `lag` — computed lag (the exporter mirrors goal DB events out to
    the `.ralph` tree; lag here means the mirror is behind)
  - `last_processed_seq` — last event exported
  - `exported_count` — total events exported (or per-pass count)
  - any other cheap, useful counters
- **Heartbeat cadence**: same consideration as goals 28–30 — coordinate
  the staleness threshold (goal 26) with the expected max pass duration.

## Scope boundaries

- Wire the log exporter only.
- Do not wire the other consumers.
- Do not modify the aggregator or endpoint.

## Tests

- The exporter publishes a heartbeat with the expected data keys on a
  work pass.
- Follow the existing exporter test pattern (inject fakes at every
  external boundary per AGENTS.md).

## Constraints

- No behavior change to log export — publishing is additive.
- Full suite must pass before completing.
- No goal/file numbers in comments (AGENTS.md).
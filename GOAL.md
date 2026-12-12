# Goal 86 — Events queue view: read API for the durable log and dead-letter store

## Context

The durable events queue (`events_log` table, consumers tracked in
`event_cursors`) and — once goal 85 lands — the dead-letter store have
no visibility outside `sqlite3` CLI queries. Goal 87 adds a side-menu
screen ("Events") that shows both side by side; this goal builds the
read API it consumes.

The screen's data model is deliberately simple (per the user's
direction): load once when the screen opens, a manual Refresh button,
**no live subscriptions and no polling**. So the API is plain
request/response JSON — no SSE, no cursors, no incremental fetch.

## What to do

### 1. Read endpoints in `server.py`

Follow the existing routing pattern in `do_GET` (path dispatch to a
handler module, like `/api/board` → board handlers). Add:

- `GET /api/events/queue` — recent durable-log rows, newest last:
  - Query params: `limit` (default 500, hard cap e.g. 2000),
    `channel` (optional filter), `after_seq` (optional).
  - Each row: `seq`, `channel`, `type` (the column added by goal 85,
    or `payload["type"]` fallback / `null`), `payload` (decoded),
    `created`.
  - Also return the consumer cursors (`event_cursors`: consumer name →
    `last_seq`) so the screen can show how far behind each consumer is.
- `GET /api/events/dead-letter` — dead-lettered rows (goal 85's
  store): `seq`/original seq, consumer, channel, payload, failed-at
  timestamp, error summary. Same `limit`/cap discipline. If goal 85
  has not landed yet, return an empty list with a note rather than
  404 — the screen must degrade gracefully.

### 2. Storage access

- Add read helpers to `ralphman/events_log/store.py` (or a small
  sibling module if the 500-line limit is a concern — currently 357
  lines): `recent_rows(limit, channel=None, after_seq=None)` and
  `cursors()`. Read-only; no new writes.
- Dead-letter reads come from goal 85's store; if absent, the handler
  returns `{"rows": [], "available": false}`.

### 3. Tests

- Python: endpoint tests following the existing server test pattern
  (`test_server_static.py` style): rows returned newest-last, limit
  cap enforced, channel filter works, cursors included, dead-letter
  endpoint degrades gracefully when the store is absent.
- No existing test may be deleted or weakened.

## Constraints

- Read-only: this goal must not change publish/ack/consumer behavior.
- No SSE subscription for this data (explicit user requirement).
- Keep files under the 500-line limit (AGENTS.md).
- Goal 77 logging discipline for any new swallow.

## Done when

- `GET /api/events/queue` and `GET /api/events/dead-letter` return
  well-formed JSON with the fields above; tests pass; full suite green.
- Commit with a concise message.

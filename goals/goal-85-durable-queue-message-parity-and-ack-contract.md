# Goal 85 — Durable queue: message parity + an explicit ack contract

## Context

`events_log.publish(channel, event_type, payload)` (`ralphman/events_log/store.py`)
feeds **two** delivery paths with different message structures:

```
publish(channel, event_type, payload)
    ├─► in-memory bus (events.py):   carries type + payload
    │       └─► sse.py (live view) — type is first-class, works
    └─► durable row (sqlite events_log): stores (channel, payload) ONLY
            └─► durable-queue consumers — the event type is never persisted
```

The durable-row consumers (`watch_dispatcher/core.py`, `chat_consumer.py`,
`pipeline_consumer.py`) therefore cannot see the event type unless a
producer happens to stamp it into the payload. Goal 82 (landed, commit
`2812708`) added producer-side stamping for board-channel events;
`publish_transition` already stamps `type` into its payload. But the
durable row itself still has no type — every consumer must guess the
payload shape, and the next producer that forgets to stamp silently
breaks its consumers again.

Second weakness: all three consumer loops ack unconditionally:

```python
for row in rows:
    self._evaluate_event(row)          # may "succeed" by doing nothing
    log.ack(CONSUMER_NAME, row["seq"]) # always runs
```

At-least-once covers **crashes only** (a raising handler skips the ack
and the batch is re-read). A handler that returns without raising but
does nothing with the row — e.g. an unrecognized payload shape — is
acked and the message is lost silently. The watch dispatcher survives
this only because its evaluation is state-derived and the coordinator
sweep re-derives the answer every ~2s. Any future consumer that treats
the message as *the work* would lose data on the first shape mismatch.

## What to do

### 1. Message parity: persist the event type with the row

- Add a `type` column to `events_log` via the existing migration
  pattern (`ralphman/migrations/board_core_migrations.py`: bump
  `user_version`, add the migration function, register it). Existing
  rows get `NULL`.
- `EventLog.publish` writes `event_type` into the new column.
- `EventLog.read_events` returns a `type` key with each row: the
  column value, falling back to `payload.get("type")` for pre-
  migration rows and for producers that stamp the payload (goal 82 /
  `publish_transition`).
- Update the three consumers to read the type from the row instead of
  guessing the payload shape. The watch dispatcher's board-channel
  branch (`_evaluate_event`) is the primary beneficiary; goal 82's
  producer-side stamping stays as-is (belt and braces — the column is
  the durable source of truth).

### 2. Explicit ack contract: ack only on handled

- The three handlers (`watch_dispatcher/core.py::_evaluate_event`,
  `chat_consumer.py::_handle_event`, `pipeline_consumer.py::_handle_event`)
  return an outcome: `handled`, `ignored` (recognized but not
  applicable to this consumer), or `failed` (an error).
- The consumer loop acks on `handled` and `ignored`; on `failed` it
  does **not** ack — the row is retried on the next pass.
- Bound the retries: a row that fails N times (suggest 5) is moved to
  a dead-letter store (a `dead_letter` table or channel) and acked
  past, with a warning log naming consumer, seq, and channel (goal 77
  discipline). This also eliminates the poison-batch infinite loop the
  NameError era demonstrated.
- Keep the existing per-pass error logging in `ThreadedService`.

### 3. Tests

- Parity: a published event's type is readable from the durable row
  without inspecting the payload; pre-migration rows (`type` NULL)
  fall back gracefully (no crash).
- Ack contract: a handler returning `failed` does not advance the
  cursor and the row is re-read; a row failing past the retry bound
  lands in the dead-letter store and the cursor advances; `ignored`
  rows are acked.
- Migration: an existing database migrates cleanly (old rows intact,
  `type` NULL, consumers still work).
- No existing test may be deleted or weakened.

## Constraints

- The migration must be additive and safe on a live database (the
  server may be running); follow the `board_core_migrations.py`
  pattern exactly.
- Do not change the in-memory bus message shape — SSE clients depend
  on it.
- Keep touched files under the 500-line limit (AGENTS.md). Current
  sizes: `events_log/store.py` 357, `watch_dispatcher/core.py` 250,
  `chat_consumer.py` 186, `pipeline_consumer.py` 137 — extract
  cohesive helpers (e.g. a shared consumer-loop module) if the ack
  contract pushes any file over.
- Follow the failure-logging discipline (goal 77): every new swallow
  logs; dead-lettering logs a warning with the identifying ids.
- Goals 82 and 83 are landed/in-flight and must not be re-done or
  reverted; this goal builds on them.

## Done when

- The durable row carries the event type; no consumer has to guess
  the payload shape.
- The consumer contract acks only on handled/ignored; failed rows are
  retried with a bound and then dead-lettered with a log record.
- Migration, parity, and ack-contract tests pass; full suite green.
- Commit with a concise message naming both halves (parity + ack
  contract).

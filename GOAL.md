# Goal 82 — Watch dispatcher: board-channel events never match (payload has no `type`)

## Context

The watch dispatcher (`ralphman/watch_dispatcher/`) consumes the durable
event log and fires watch subscriptions when a goal or feature reaches a
watched state. Its board-channel branch is dead code:

```python
# ralphman/watch_dispatcher/core.py, _evaluate_event
if channel == events_log.BOARD_CHANNEL:
    event_type = payload.get("type") or ""
    if event_type in _CARD_EVENTS:
        ...
```

No producer ever puts a `type` field in a board-channel payload:

- `ralphman/board_api/cards.py` publishes `{"card": card}` /
  `{"cardId": ...}` / `{"feature": feature}`.
- `ralphman/scheduler.py` `publish_card_moved` publishes `{"card": card}`.
- `events_log.EventLog.publish(channel, event_type, payload)` passes the
  event type as a **separate argument**: it is used for the in-memory SSE
  bus fan-out only. The durable row stores `(channel, payload)` — the
  type is never persisted.

So `payload.get("type")` is always `""`, the branch matches nothing, and
every board-channel event is silently ignored. This has been broken since
the dispatcher was created (goal 29, commit `5c72b0c`); it was masked by
the `_CARD_EVENTS` NameError (fixed in commit `4cd7772`), which crashed
the consumer before this branch ever mattered.

Note: the SSE multiplexing work (commit `af727d1`) is **not** related —
`sse.py` consumes the in-memory bus event, where the type is a
first-class field, and that path works.

## What to do

### 1. Stamp the event type into the payload at the producers

- `ralphman/board_api/_common.py` `_publish_board(event_type, payload)`:
  publish a payload that includes `"type": event_type` (shallow-copy the
  payload and set the key; do not mutate the caller's dict).
- `ralphman/scheduler.py` `publish_card_moved`: same — include
  `"type": "card_moved"` in the published payload.
- Keep the existing payload shapes otherwise intact (`{"card": ...}`,
  `{"cardId": ...}`, `{"feature": ...}`) — the dispatcher and the SSE
  clients read those keys.

### 2. Verify the consumer side needs no change

`_evaluate_event` already reads `payload.get("type")` and then
`payload.get("card")` / `payload.get("feature")` — with the producers
stamping `type`, the branch works as written. Do not restructure the
consumer.

### 3. Regression test

Add a test to `ralphman/tests/test_watch_dispatcher.py` that exercises
the board-channel hook path end to end:

- Create a chat, a card, and a subscription (`goal` / `done`).
- Move the card to `done` in the store (the dispatcher re-reads
  authoritative state, so the DB must reflect the move).
- Publish a board-channel `card_moved` event through the same producer
  path the server uses (or `events_log.publish` with the stamped
  payload shape).
- Run `dispatcher.consume_once()` and assert the subscription fired and
  the resume entry point was called for the chat.

The test must fail against the current code (empty `type`) and pass
after the fix.

## Constraints

- Pure additive change to payloads; no consumer restructuring.
- Do not delete or weaken existing tests.
- Keep touched files under the 500-line limit (AGENTS.md).
- Follow the failure-logging discipline (goal 77): any new swallow must
  log.

## Done when

- A board-channel `card_moved` event published by either producer fires
  a matching pending subscription through the hook path.
- The new regression test passes; the full suite is green.
- Commit with a concise message naming the payload-shape mismatch.

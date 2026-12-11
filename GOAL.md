# Goal 27: Durable event queue (SQLite-backed producer-consumer log)

The system has no durable producer-consumer channel. `ralphman/events.py`
is a pure in-memory fan-out bus: dict of channel -> list of
`queue.Queue` (max 256), `put_nowait` publish, subscriber dropped on
overflow, nothing persisted, single-process, lost on restart. It is a
UI transport for SSE, not a queue. Watch subscriptions (Goal 28+),
the scheduler-coordinator handoff (Goal 32), and replay-based recovery
(Goal 33) all need a durable signal channel: "this transition just
happened, here is the payload", delivered at-least-once, surviving
restarts.

## Scope

1. New migration in `ralphman/migrations/board_migrations.py`:
   - an events log table in board.db: autoincrement `seq` (primary
     key), `channel` (topic name), `payload` (JSON text), `created`
     (REAL).
   - a consumer-cursor mechanism for at-least-once delivery (e.g. a
     cursors table keyed by consumer name, or a per-consumer
     high-water-mark column — decide and document).
2. Retrofit the existing publish sites so each publish writes a
   durable row *in addition to* the in-memory bus fan-out. The
   producers already funnel through a small number of call sites:
   - `ralphman/board_api.py`: `_publish_board` (board channel),
     `_publish_pipeline` (feature channels), the card poller's
     `card-<id>` publishes.
   - `ralphman/chat_api.py` / `ralphman/chat_engine.py`: chat-channel
     publishes (turn lifecycle, `chat_updated`, `turn_error`).
   - `ralphman/scheduler_service.py` publishes only via the
     `board_api` helpers — no direct bus access.
3. Topic naming: reuse the existing channel names (`board`,
   `card-<id>`, `feature-<id>`) and add internal topics for state
   transitions the watch machinery needs, e.g. `goal.transition`,
   `feature.transition`, `pipeline.finished`. Document the taxonomy.
4. Retention/pruning: the log grows without bound; cap by age or row
   count (decide; a simple "prune rows older than N days / beyond N
   rows, keep consumer cursors valid" policy is fine).
5. Atomicity rule: a producer writes the durable row and the bus
   publish in one step (same transaction where the row write is
   involved), so a consumer never sees a transition the log missed.

## Key decisions to settle in this goal

- Cursor model: single global cursor vs per-consumer cursors.
- Whether chat-channel events go in the durable log at all (they are
  high-volume and UI-oriented) or only board/feature/pipeline topics.
  Recommendation: internal topics only; the UI channels stay
  in-memory.
- Pruning policy and its interaction with slow consumers (a consumer
  whose cursor falls behind the pruned window must be reset, not
  stuck).

## Explicitly out of scope

- SSE resume/replay for UI clients: clients already refetch full
  state from the API; the bus does not need replay for the UI.
- Any consumer logic (the dispatcher is Goal 29).
- Replacing or changing the in-memory `EventBus` behaviour.

## Tests

- Migration test: fresh board.db gets the new tables; existing dbs
  migrate cleanly.
- Producer test: publishing through the retrofit sites writes a log
  row with the right channel/payload and still fans out on the bus.
- Consumer test: a consumer reads events after its cursor, advances
  the cursor, and re-reads nothing; a second consumer with its own
  cursor sees the same events independently.
- Durability test: events written before a "restart" (new store
  instance on the same db file) are still readable.
- Pruning test: old rows are removed and a lagging cursor is handled
  per the documented policy.
- Run the full suite (`python run_tests.py`) — all suites must pass.

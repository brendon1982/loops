# Goal 29: Watch dispatcher — evaluate, fire, serialize per chat

The consumer side of the watch machinery. When a board event lands,
pending subscriptions whose condition is now satisfied must be fired:
the notification is delivered to the target chat as a tool-result
message pair (Goal 30 defines the delivery mechanics), serialized
against any turn already in flight.

## Scope

1. A dispatcher that consumes the durable queue (Goal 27): on a
   relevant event (`goal.transition`, `feature.transition`,
   `pipeline.finished`, or board-channel transitions), it evaluates
   pending `watch_subscriptions` rows (Goal 28).
2. **Authoritative-state rule**: the evaluator always re-reads the
   current state from the DB (goal column, feature status) before
   firing — never trusts the event payload alone. This keeps firing
   correct under at-least-once delivery and duplicate/lost events
   (idempotent fire: a subscription already `fired` is skipped).
3. Firing: mark the subscription `fired` (with `fired_at`), then
   enqueue a notification for the target chat. The notification is
   delivered as a message pair appended in one step:
   - an assistant message carrying a **copy of the watch tool call
     with a fresh call_id** (a message-level artifact only — the
     subscription table still holds exactly one subscription; no
     re-registration),
   - followed by the `tool`-role result for that fresh call_id,
     containing the outcome (final goal record / feature status,
     recent history rows — reuse the formatting helpers from the
     watch tools).
4. Per-chat serialization: if the chat has a turn in flight, the
   notification waits in a per-chat pending queue and is delivered
   when the turn completes. `TurnBusyError` becomes a queue instead
   of a rejection. Delivery runs a resume turn via the Goal 30
   entry point.
5. Coalescing: multiple satisfied subscriptions for the same
   chat+target produce one notification per subscription (no
   storms); if several goals of one feature fire together, each
   subscription still fires exactly once.
6. Failure handling: chat deleted between fire and delivery ->
   subscription expires, notification dropped silently (logged).
7. Safety-net sweep: the coordinator's housekeeping thread (the
   existing `_run` loop that does `refresh_attention`) periodically
   re-evaluates pending subscriptions, so transitions that bypassed
   the hooks (manual DB moves, direct store writes) still fire. The
   sweep is a backstop, not the primary mechanism — the hook path is.

## Key decisions to settle in this goal

- Where the dispatcher runs: its own consumer thread vs the
  housekeeping thread vs the scheduler thread. Recommendation: a
  dedicated consumer thread fed by the durable queue, with the
  housekeeping sweep as backstop.
- Notification result content: keep it bounded (final record + a few
  history rows), mirroring the old `goal_watch` output shape.

## Explicitly out of scope

- The chat-engine resume entry point and placeholder injection
  (Goal 30) — the dispatcher writes messages via the chat store and
  requests a resume turn; it does not run turns itself.
- The `feature_watch` tool (Goal 31).

## Tests

- Fire test: a goal reaching `done` fires its pending subscription;
  the subscription is marked `fired`; the chat receives the
  message pair with matching call_ids.
- Idempotency test: a duplicate event for an already-fired
  subscription fires nothing.
- Serialization test: a notification arriving mid-turn is queued and
  delivered after the turn completes, in order.
- Coalescing test: three goals of one feature finishing produce one
  notification per subscription.
- Expiry test: chat deleted before delivery -> subscription expires,
  no crash.
- Sweep test: a manual column move (no hook event) still fires via
  the housekeeping sweep.
- Run the full suite (`python run_tests.py`) — all suites must pass.

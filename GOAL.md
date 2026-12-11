# Goal 33: Crash recovery by replay of the durable queue

`Coordinator.recover()` exists because in-flight state dies with the
process: at startup it marks every `running` pipeline run of a
`reviewing` feature as `failed` with a recovery outcome, flags the
feature `attention`, and leaves the partial pipeline for the user to
re-run. That is deliberate degradation — but with the durable queue
(Goal 27) and durable subscriptions (Goal 28), recovery can *replay*
instead of only degrading.

## Scope

1. **Notification replay**: undelivered watch notifications survive
   restarts by construction (subscriptions are DB rows; the
   dispatcher re-evaluates them). Verify and test that a restart
   between "condition satisfied" and "notification delivered" still
   delivers exactly once after restart (idempotent fire per Goal 29).
2. **Pipeline round re-queueing**: a pipeline run interrupted by a
   restart (status `running` at startup) can be re-queued on the
   durable queue for the consumer to resume or re-run, instead of
   only being marked failed. Decide the semantics carefully:
   - Option A (recommended): keep the existing "user decides"
     semantics — mark the run failed and flag attention, but also
     publish a `pipeline.interrupted` event so the UI/agent can see
     what happened and a re-run is one action away.
   - Option B: auto-re-queue the round. Riskier: a step that crashed
     the process may crash it again in a loop.
   The card should settle on A unless there is a strong reason for B;
   the point of this goal is that replay makes the *choice*
   recoverable, not that it must be automatic.
3. **Consumer cursor hygiene**: on startup, validate consumer
   cursors against the pruned window (Goal 27's policy) and reset
   lagging cursors per the documented rule, so a restart never
   strands a consumer.
4. Keep `recover()`'s existing behaviour for the cases it already
   handles correctly; this goal adds replay capability around it,
   not a replacement.

## Explicitly out of scope

- SSE resume for UI clients (clients refetch state from the API).
- The durable queue itself (Goal 27) and the dispatcher (Goal 29).

## Tests

- Notification replay test: restart between fire and delivery ->
  exactly one delivery after restart.
- Interrupted-run test: a `running` pipeline run at startup is
  handled per the settled semantics (Option A: failed + attention +
  `pipeline.interrupted` event published).
- Cursor hygiene test: a cursor behind the pruned window is reset
  per policy and the consumer continues.
- Regression: existing `recover()` tests still pass.
- Run the full suite (`python run_tests.py`) — all suites must pass.

# Goal 35: Consumer shutdown integration — clean drain of all background consumers

The durable-queue work (Goals 27-34) introduces long-lived background
consumer threads that today's shutdown path does not know about. The
server already has a solid shutdown backbone — `ralphman/processes.py::
shutdown_all()` (idempotent; wired to SIGTERM, the `finally` block in
`server.main`, and an `atexit` backstop) stops the scheduler, cancels
chat turns via the `shutdown_event`, drains SSE handlers, waits
briefly for turn workers, and closes the chat store. The new consumers
must be wired into that same sequence.

This is a separate goal on purpose: shutdown ordering is a
cross-cutting concern, and one card with one consistent drain policy
plus one integration test beats three cards each improvising their own
shutdown.

## Consumers to cover

1. **Watch dispatcher consumer thread** (Goal 29): consumes the
   durable queue, evaluates subscriptions, enqueues notifications.
2. **Pipeline consumer thread** (Goal 32): runs review pipelines off
   the scheduler thread. The hard case — a pipeline run is long
   (agent runs with model calls and tool subprocesses).
3. **Classification consumer** (Goal 34): queued chat-classification
   jobs with retry.
4. **Housekeeping sweep** (existing coordinator `_run` loop, now also
   evaluating watch subscriptions per Goal 29): already stopped via
   `Coordinator.stop()`, but the new subscription-evaluation work
   must respect the stop event.

## Required shutdown behaviour

1. Every new consumer gets a stop event checked at its loop top and
   between units of work (the established pattern: the loop engine's
   `cancel_event`, the chat turn's `should_cancel`).
2. Bounded drain: on stop, each consumer finishes or abandons its
   current unit of work within a bounded grace period, then exits.
   No consumer may block shutdown indefinitely.
3. **Pipeline consumer specifics**: on shutdown, cancel the in-flight
   agent run via the runner's existing `cancel_event` machinery (the
   runner already returns status `stopped` on cancellation and kills
   tool subprocess trees). The interrupted run is left `running` in
   the DB for Goal 33's startup recovery to handle — do NOT attempt
   to finish a pipeline during shutdown.
4. **Ordering**: consumers join BEFORE the store-close step in
   `shutdown_all()`, so no consumer is mid-transaction on board.db or
   a chat db when connections close. The existing sequence
   (scheduler stop -> turn cancel -> SSE drain -> worker wait ->
   store close) gains a "consumer drain" step in the right position.
5. **Mid-delivery safety**: the dispatcher may mark a subscription
   `fired` and die before the notification is delivered. This is
   SAFE by design (at-least-once + Goal 33's replay) — but only if
   fire and delivery stay idempotent. Implementers must not "fix"
   this by making fire-and-deliver non-idempotent; the recovery path
   owns it.
6. Shutdown must complete within the existing bounded-wait budget;
   a consumer that ignores its stop event is abandoned (logged), not
   waited on forever.

## Explicitly out of scope

- Changing the existing shutdown backbone (SIGTERM/atexit wiring,
  scheduler stop, turn cancellation, SSE drain) — it works; this goal
  only adds the new consumers to it.
- Goal 33's startup recovery semantics (this goal only guarantees
  the DB is left in a state that recovery can handle).
- The durable queue itself (Goal 27) and the consumers' core logic
  (Goals 29/32/34).

## Tests

- Dispatcher drain test: shutdown with a pending notification leaves
  the subscription in a recoverable state (pending or fired-with-
  replay) and the process exits within the timeout.
- Pipeline cancel test: shutdown during an in-flight pipeline run
  cancels the agent run (status `stopped`), kills tool subprocesses,
  leaves the run `running` in the DB for recovery, and exits within
  the timeout.
- Classification drain test: shutdown mid-job leaves the job
  unclaimed/retryable (the `claim_classification` guard prevents
  double-processing after restart).
- Ordering test: no consumer connection is open when the stores
  close (no `ResourceWarning: unclosed database`, no mid-transaction
  close).
- Idempotency test: `shutdown_all()` called twice (signal path +
  atexit) still drains each consumer exactly once.
- Integration test: full server shutdown with all consumers active
  (dispatcher, pipeline, classification, housekeeping) exits cleanly
  within the bounded budget.
- Run the full suite (`python run_tests.py`) — all suites must pass.

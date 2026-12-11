# Goal 34: Chat classification as a queued job

`chat_classifier.maybe_classify_chat` is a fire-and-forget
daemon-thread spawn after a chat turn completes. If the server
restarts mid-classification, the chat stays unclassified forever —
there is no retry and no record that the job was ever pending. With
the durable queue (Goal 27) this becomes a queued job with retry.

## Scope

1. Replace the daemon-thread spawn with a durable job: the
   classification request is recorded (a queued job row or a
   `classify` event on the durable queue) and a consumer performs
   `run_chat_turn`-based classification with retry on failure.
2. Retry semantics: a failed classification retries a bounded number
   of times (decide: e.g. 3 attempts with the existing
   `claim_classification` guard preventing double-classification —
   that guard already exists in `ralphman/chats.py` and should be
   kept as the idempotency mechanism).
3. The cheap guard (`is_classified`) stays: already-classified chats
   never enqueue.
4. Failure isolation preserved: classification failures must never
   affect the completed turn (the current code's contract) — the
   queued job makes this stronger, since the turn no longer spawns
   anything.

## Key decisions to settle in this goal

- Job representation: a dedicated jobs table vs a queue topic.
  Recommendation: a queue topic (`chat.classify`) with the existing
  `classified` column + `claim_classification` as the idempotency
  guard — no new table needed.
- Whether the card-poller push replacement (board_api's DB polling
  for SSE card events becoming a durable-log consumer) belongs here.
  Recommendation: **no** — keep it out; the poller works and the
  payoff is smallest. Note it as future work in the card's history.

## Explicitly out of scope

- The card poller replacement (future work, noted above).
- The durable queue itself (Goal 27).

## Tests

- Queue test: a completed first turn enqueues a classification job;
  the consumer classifies the chat; `classified` is set.
- Retry test: a failing classification retries up to the bounded
  count, then gives up without affecting anything else.
- Idempotency test: two consumers (or a restart mid-job) do not
  double-classify (`claim_classification` guard).
- Isolation test: a classification failure never touches the
  completed turn's state.
- Run the full suite (`python run_tests.py`) — all suites must pass.

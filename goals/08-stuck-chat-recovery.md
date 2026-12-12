# Stuck-chat recovery: chats left unclassified by a dead consumer

The auto-classifier's once-per-chat guard is a DB column
(`chats.classified`), and the claim (`claim_classification`) sets it
atomically before the model call. When a consumer thread dies between
claim and rename — or when the durable job is never read because the
consumer is dead — the chat is left in a stuck state:

- `classified = 1` but the title is still the default (claimed, never
  renamed): the cheap guard in `maybe_classify_chat` sees
  `is_classified` and never re-enqueues. The chat stays untitled
  forever.
- `classified = 0` with a default title and a queued job above the
  consumer's cursor: the job is unread; nothing re-enqueues it.

Observed in production: two chats renamed-but-unclassified and one
chat with an unread `chat.classify` job, all after the consumer thread
died on a transient SQLite error.

## 1. Startup sweep

On server start (after consumers are wired and the watchdog pass has
run), sweep the chat catalogue for stuck chats:

- `classified = 1` AND default title AND has messages → release the
  claim (`release_claim`) and re-enqueue a `chat.classify` job, so the
  live consumer retries. Log each recovery at info with the chat id.
- `classified = 0` AND default title AND has messages AND an unread
  job exists above the consumer cursor → nothing to do (the consumer
  will read it); but if no job exists (e.g. the producer's publish was
  lost), re-enqueue. Log each recovery.

The sweep must be idempotent and bounded (one pass, no polling loop),
and must not fight a live consumer (the claim guard makes a concurrent
re-enqueue harmless — a duplicate job loses the claim).

## 2. Recovery on watchdog restart

When the watchdog revives a dead chat consumer, the same sweep should
run for that subsystem's stuck state (a chat claimed by the dead
thread is exactly the stuck state above). Wire the sweep into the
watchdog's restart path, or run it on a timer alongside the watchdog
pass — decide and document.

## 3. Producer-side resilience

`maybe_classify_chat` publishes on the durable log; if the publish
raises (transient store failure), the turn worker's `except` swallows
it with a stderr print. Convert that to a logged warning (logging
discipline) and consider a best-effort re-enqueue on the next turn of
the same chat (the cheap guard already passes when `classified = 0`).

## Tests

- A chat claimed-but-untitled (simulated by setting `classified = 1`
  with a default title) is recovered by the startup sweep: claim
  released, job re-enqueued, and a live consumer renames it.
- A chat with an unread job is left alone (the consumer reads it).
- A chat with a non-default title is never touched (manual rename
  respected).
- The sweep is idempotent (running it twice enqueues at most one job
  per chat).

## Dependencies

Depends on the consumer-loop ack-hardening goal and the liveness
watchdog goal (recovery is only useful once the consumer is guaranteed
alive to process the re-enqueued jobs).
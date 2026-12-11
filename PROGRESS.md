# Progress

## Goal 34: Chat classification as a queued job

### Iteration 1 — inspection only (no code changes yet)

Explored the workspace and mapped every touch point for the goal. No
implementation work has been done yet.

**Current state of the code (verified by reading):**

- `ralphman/chat_classifier.py` — `maybe_classify_chat` still spawns a
  daemon thread (`_run`/`_inflight` set) after a turn; `classify_chat`
  does the one-shot model call; `_release_claim` resets `classified=0`
  on failure.
- `ralphman/chat_api.py` — the turn worker calls
  `chat_classifier.maybe_classify_chat(store, chat_id, settings)` after
  `run_chat_turn` completes (wrapped in try/except for isolation).
- `ralphman/chats.py` — `is_classified`, `mark_classified`,
  `claim_classification` (atomic conditional UPDATE + flush) all exist
  and are the idempotency mechanism to keep.
- `ralphman/events_log.py` — durable queue (goal 27): `publish`,
  `read_events(consumer, channel=...)`, `ack`, per-consumer cursors,
  `set_default_log` test seam. Topic constants live here
  (e.g. `FEATURE_REVIEWABLE_TOPIC`).
- `ralphman/pipeline_consumer.py` — the pattern to mirror: a
  `PipelineConsumer` daemon thread with `CONSUMER_NAME`,
  `POLL_INTERVAL`, `start/stop`, `consume_once`, injectable `run_fn`
  seam, ack-after-processing (at-least-once), poisoned events still
  acked.
- Wiring points: `ralphman/paths.py` (lazy module-level slots +
  `configure()` stop/reset), `ralphman/scheduler_service.py`
  (`get_pipeline_consumer`, `_start_pipeline_consumer`,
  `system_start`/`system_stop`), `ralphman/server.py` (starts the
  consumer at boot, ~line 347).
- Tests: `ralphman/tests/test_chat_classifier.py` (existing goal-2
  tests, thread-based — will need rework), `test_coordinator.py`
  (PipelineConsumer usage pattern), `test_watch_dispatcher.py`
  (ChatStore + EventLog + fake seam pattern), `db_template.py`
  (template mixins), `test_module_split.py` (public-name smoke test —
  add the new module's names there).

**Design settled for implementation (per GOAL.md recommendations):**

- New durable topic `chat.classify` (constant in `events_log.py`);
  producer = `maybe_classify_chat` (keeps the cheap `is_classified` +
  default-title + has-messages guards, then publishes instead of
  spawning a thread). No claim at enqueue time.
- New consumer module (e.g. `ralphman/chat_consumer.py`) mirroring
  `PipelineConsumer`: own cursor name, `consume_once` reads
  `chat.classify`, per event: `claim_classification` guard (idempotency
  — a second consumer/replay loses the claim and skips), classify with
  bounded retries (e.g. 3 attempts), release the claim on final failure
  so a later turn can re-enqueue, ack after processing.
- Consumer needs the chat store + settings; inject seams for tests
  (fake `chat_fn` via the existing `chat_classifier._test_chat_fn` or a
  constructor seam).
- Wire into `paths.py` (slot + configure stop), `scheduler_service.py`
  (getter + start in `system_start`/boot), `server.py` boot, and
  `test_module_split.py`.
- Card-poller replacement stays out of scope (note as future work).

### Iteration 2 — implementation done; tests partially green

All code changes for goal 34 are in place (uncommitted):

1. `events_log.py`: added `CHAT_CLASSIFY_TOPIC = "chat.classify"`.
2. `chat_classifier.py`: `maybe_classify_chat` now publishes a
   `chat.classify` job on the durable queue (no thread, no claim at
   enqueue; cheap guards kept). Dropped `_inflight`/`_run`/threading;
   `_release_claim` renamed to public `release_claim`; `classify_chat`
   now honours the `_test_chat_fn` seam when `chat_fn` is None.
3. New `ralphman/chat_consumer.py`: `ChatConsumer` (mirrors
   `PipelineConsumer`): `CONSUMER_NAME = "chat-consumer"`,
   `MAX_ATTEMPTS = 3`, claim guard via `claim_classification`, bounded
   retry loop, `release_claim` on give-up, ack-after-processing,
   injectable `settings_fn`/`classify_fn` seams.
4. Wiring: `paths.py` (`chat_consumer` slot + configure stop),
   `scheduler_service.py` (`get_chat_consumer`, `_start_chat_consumer`,
   started in `system_start`, stopped in `system_stop`), `server.py`
   boot, `test_module_split.py` (new `test_chat_classifier` /
   `test_chat_consumer` name checks + topic constants).
5. `test_chat_classifier.py` fully reworked: 11 tests including the
   four goal-34 tests (queue, retry, two-consumer idempotency,
   crash-before-ack replay, isolation).

**Root cause found and fixed mid-iteration:** the consumer's
`try: from ralphman import chat_classifier` succeeds in test mode
(workspace root on sys.path), so the consumer used a *second* module
instance — the `_test_chat_fn` seam and `set_default_log` never reached
it (the documented dual-import pattern; `test_coordinator.py` aliases
`coordinator_module.events_log` the same way). Fixed in the test file
by aliasing `chat_classifier = chat_consumer.chat_classifier` and
`events_log = chat_consumer.events_log`.

**Current test state (verified by running
`python -m unittest ralphman.tests.test_chat_classifier -v`):** 7 of 11
pass; 4 failures remain, all the same shape — the *producer* side
(`chat_api`'s turn worker calling the top-level `chat_classifier`,
which publishes via the top-level `events_log` default log) and the
test's aliased `events_log` now point at different module instances /
default logs, so jobs published by the turn worker are not seen by the
test's `self.log` (e.g. `test_first_turn_enqueues_job_and_consumer_classifies`
reads 0 rows; `test_second_turn_does_not_reclassify` consumes 0).

**Next concrete step:** fix the producer/consumer module-instance split
in the test (or better, in the code): make `chat_classifier` resolve
`events_log` the same way the consumer does. Cleanest options:

- In `chat_classifier.maybe_classify_chat`, import events_log with the
  same try/except pattern as `chat_consumer.py` (`try: from ralphman
  import events_log except ImportError: import events_log`) — but note
  the try-branch succeeds in tests too, so instead alias in the test:
  set `chat_api.chat_classifier` is the same top-level module, so the
  real fix is to make the test's `paths.configure`-created turn worker
  and the consumer share one `events_log` instance. Simplest robust
  approach: in the test, after importing, do
  `chat_classifier.events_log = events_log`-style aliasing is not
  possible (module-level import inside the function). Preferred:
  change `maybe_classify_chat` to call a module-level helper that uses
  `events_log.get_default_log()` via the *same* import the consumer
  uses, and in the test alias `chat_consumer.events_log` to the
  top-level `events_log` (`chat_consumer.events_log = events_log`)
  BEFORE any consumer is constructed — i.e. point the consumer's
  module object at the test's module, not vice versa. Then re-run the
  classifier suite, then `python run_tests.py` (full suite), then
  commit.


### Iteration 3 — root cause of the last failure found; suite green

The remaining failure (`test_first_turn_enqueues_job_and_consumer_classifies`
reading 0 rows) was **not** the module-instance split — that was already
fixed in iteration 2 (the producer's `from ralphman import events_log`
try-import makes producer and consumer share one module in tests;
verified with a standalone repro that published 1 row).

**Actual root cause: a test race.** `_wait_turn` polled
`turn_manager_module.manager.is_running(chat_id)`, which flips to False
the moment `run()` sets `turn.state = "completed"` — *before* the
worker's post-turn classification dispatch (the durable publish) runs.
The test then read the queue before the publish landed. The standalone
repro only passed because it slept 0.2s after the turn ended.

**Fix:** `_wait_turn` now joins the turn's worker thread
(`turn.thread.join(timeout)`) instead of polling `is_running`, so the
test only proceeds once the worker — including the publish — has fully
finished.

**Also done this iteration:**

- Noted the card-poller replacement as future work in
  `ralphman/board_api.py`'s poller design comment (per GOAL.md: out of
  scope, but the note belongs in the card's history).
- `python -m unittest ralphman.tests.test_chat_classifier -v`: 11/11 OK.
- `python run_tests.py`: **12/12 test files passed** (full suite green).

Goal 34 is complete: producer publishes `chat.classify` on the durable
queue (cheap guards kept, no thread), `ChatConsumer` claims + classifies
with bounded retries (MAX_ATTEMPTS=3) and releases the claim on give-up,
`claim_classification` is the idempotency guard, and the completed turn
is never touched. Ready to commit.

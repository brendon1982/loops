# Goal 2 — Inject boundary fakes in consumer/coordinator test bases

## Problem

Several test bases construct production services with their production
defaults, leaving a real external boundary one stray event row away:

1. **`ralphman/tests/consumer_shutdown_helpers.py`** (`ConsumerShutdownTestBase`,
   used by `test_consumer_shutdown_dispatcher.py`,
   `test_consumer_shutdown_paths.py`, `test_consumer_shutdown_pipeline.py`)
   builds `chat_consumer.ChatConsumer(...)` with **no `classify_fn`**.
   The consumer's `_run_classify` then defaults to the real
   `chat_classifier.classify_chat` — a real HTTP call. Today nothing
   publishes `chat.classify` rows into its temp log, so it never fires,
   but "nothing triggers it today" is not isolation.
2. **`ralphman/tests/test_subsystem_crash_logging.py`** builds a
   `ChatConsumer` with no `classify_fn` (same situation), and two
   `Coordinator(..., agent_runner=None)` instances. `agent_runner=None`
   defaults to the real `ralphman.agent.runner.run_agent`, which makes
   real model calls. The tests replace `refresh_attention` and the
   board has no reviewable features, so the runner never fires — same
   latent risk.
3. **`ralphman/tests/test_threaded_service_lifecycle.py`** builds a
   `ChatConsumer` with no `classify_fn` in two places.

This violates the AGENTS.md rule that test bases constructing
production services must inject fakes at every external boundary.

## What to do

### 1. Add `classify_fn` to every seam-less `ChatConsumer` construction

For each of the four sites above, pass an explicit `classify_fn` fake
(e.g. a recorder that appends the chat id and returns True, or a
no-op returning True — whichever fits the test's intent). The fake
must be inert: no network, no store writes beyond what the test
asserts.

Note `ChatConsumer` already has the `classify_fn` seam
(`chat_consumer.py`); no production change should be needed. If a
construction site genuinely cannot use the seam, add one to the
service rather than relying on the default never firing.

### 2. Replace `agent_runner=None` with an explicit fake

In `test_subsystem_crash_logging.py`, pass a fake runner (a callable
recording its arguments and returning a canned result) instead of
`None`. The tests' intent is crash-logging of the coordinator loop,
not the runner's behavior, so the fake must never be called in the
passing path — but if it ever is, the test should fail loudly rather
than make a real model call.

### 3. Run the tests

- Narrowest first: the three affected modules
  (`test_consumer_shutdown_dispatcher`, `test_consumer_shutdown_paths`,
  `test_consumer_shutdown_pipeline`, `test_subsystem_crash_logging`,
  `test_threaded_service_lifecycle`).
- Then the full suite (`python run_tests.py`) — green, test count
  unchanged. No test may be deleted, skipped, or weakened.

## Acceptance criteria

- No `ChatConsumer` construction in `ralphman/tests/` relies on the
  default `classify_fn` (grep for `ChatConsumer(` and check each site).
- No `Coordinator` construction in tests relies on the default
  `agent_runner`.
- Full suite green, test count unchanged.

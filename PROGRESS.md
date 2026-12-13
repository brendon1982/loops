# Goal 2 — Inject boundary fakes in consumer/coordinator test bases

## Status: COMPLETE

All acceptance criteria met and verified.

## Changes

1. **`ralphman/tests/consumer_shutdown_helpers.py`** (`ConsumerShutdownTestBase`)
   - `ChatConsumer` now gets an injected `classify_fn` (resolved per
     attempt via `self.classify_fn`, mirroring the classifier's own
     `_test_chat_fn` seam) plus `settings_fn=lambda: {}`. The base fake
     records the chat id into `self.classify_calls` and returns True —
     inert, no network.
2. **`ralphman/tests/test_consumer_shutdown_pipeline.py`**
   - `ClassificationDrainTest` previously monkeypatched
     `chat_classifier._test_chat_fn` (which only worked because the
     consumer used the default classify path). It now sets
     `self.classify_fn` to a blocking fake on the base's seam — same
     assertions, stronger isolation. Removed the now-unused
     `chat_consumer_classifier` import.
3. **`ralphman/tests/test_subsystem_crash_logging.py`**
   - `ChatConsumer` construction gets `classify_fn=lambda ...: True`.
   - Both `Coordinator(..., agent_runner=None)` sites now pass
     `_forbidden_runner`, which raises `AssertionError` if ever called
     (the passing path never calls it; a call fails loudly instead of
     making a real model call).
4. **`ralphman/tests/test_threaded_service_lifecycle.py`**
   - All three `ChatConsumer` constructions get
     `classify_fn=lambda ...: True`.

## Verification

- Grep: every `ChatConsumer(` in `ralphman/tests/` passes `classify_fn`;
  no `Coordinator(` in tests relies on the default `agent_runner`.
- Affected modules: `python -m unittest` on the five modules — 24 tests, OK.
- Full suite: `python run_tests.py` — 164 modules, 2064 tests, 0 failures;
  js 19 files, 0 failed. Test count unchanged; nothing deleted, skipped,
  or weakened.
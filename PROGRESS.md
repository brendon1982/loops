# Progress

## Goal 19: Fix the classification-drain test race — DONE

### Diagnosis (confirmed, per GOAL.md)

The test's `finally` block waited on `not self.chat_consumer.is_running`,
but `ThreadedService.stop()` nulls `self._thread` immediately after the
bounded join regardless of whether the abandoned thread exited, so
`is_running` flips to `False` while the abandoned daemon thread is still
mid-classification. When the test then released the gate and read the
event log, the abandoned thread could ack the `chat.classify` event
between the gate release and the `read_events` call — advancing the
`chat-consumer` cursor past the event and making the "still queued"
assertion fail intermittently.

### Fix (test-only, no production changes)

`ralphman/tests/test_consumer_shutdown_pipeline.py`,
`ClassificationDrainTest.test_shutdown_mid_classification_leaves_job_retryable`:

- Moved all assertions (claim-guard checks and the un-acked-event
  `read_events` check) **inside the `try` block**, so they run while the
  blocking `classify_fn` fake still holds the consumer thread on the
  gate — the abandoned thread cannot reach `consume_rows`' ack before
  the assertions execute.
- The `finally` block now releases the gate and waits (bounded, 5s) on
  a new `released` event that the fake sets after `gate.wait()` returns,
  replacing the racy `not is_running` wait. The abandoned thread is
  guaranteed to finish before `tearDown` runs.
- No assertions weakened, no sleeps added, no test deleted; the same
  assertions hold with the same intent ("the event is still queued for
  restart").

Production code untouched: `stop()` nulling the thread handle after the
bounded join is the documented abandon policy, not a bug — the fix
belongs in the test's synchronization gate.

### Verification

- `python -m unittest ralphman.tests.test_consumer_shutdown_pipeline`
  run 20 times in a row: 20/20 OK.
- Full suite (`python run_tests.py`): PASS — 174 modules, 2134 tests,
  0 failures; 19 JS files, 0 failed. The module ran under full-suite
  parallel load as part of that run.
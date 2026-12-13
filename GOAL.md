# Goal 19: Fix the classification-drain test race

## The failure

`ralphman/tests/test_consumer_shutdown_pipeline.py::ClassificationDrainTest::test_shutdown_mid_classification_leaves_job_retryable`
fails intermittently (~1 in 8 runs when repeated; shows up reliably under
full-suite load). The failing assertion is at the end of the test:

```python
rows = self.log.read_events(chat_consumer.CONSUMER_NAME,
                            channel=events_log.CHAT_CLASSIFY_TOPIC)
self.assertTrue(any(
    (row.get("payload") or {}).get("chatId") == chat_id
    for row in rows))
```

It asserts the durable `chat.classify` event is still queued (un-acked)
after shutdown, so a restart re-reads it.

## Root cause (already diagnosed — do not re-investigate from scratch)

The test's synchronization gate waits on the wrong signal:

1. The test publishes the classify event, starts the consumer, and waits
   for the blocking `classify_fn` fake to be entered (job in flight).
2. `stop(timeout=0.2)` is called. The bounded drain expires (the in-flight
   job holds the thread) and the thread is abandoned — but the abandoned
   daemon thread keeps running.
3. The test's `finally` block waits for `not self.chat_consumer.is_running`.
   **But** `ThreadedService.stop()` (ralphman/threaded_service.py) sets
   `self._thread = None` immediately after the bounded join, regardless of
   whether the thread actually exited. `is_running` (line ~101) returns
   `self._thread is not None and self._thread.is_alive()` — so it flips to
   `False` the moment `stop()` returns, while the abandoned thread is still
   mid-classification.
4. The abandoned thread finishes classification, `_handle_event` returns
   `HANDLED`, and `consume_rows` (ralphman/consumer_loop.py) calls
   `log.ack(consumer, seq)` — advancing the `chat-consumer` cursor past the
   event.
5. The test then calls `read_events`, which defaults to reading after the
   consumer's stored cursor (`event_cursors.last_seq`). If the ack landed
   between step 3 and step 5, the cursor is past the event, `read_events`
   returns nothing, and the assertion fails.

The window is tiny, which is why the test passes in isolation most of the
time and fails under load.

## The fix

Make the test's gate observe the abandoned thread's actual completion
instead of `is_running`. The test already controls the job's lifetime via
the `gate` event and the blocking `classify_fn` fake — use that:

- Have the blocking fake (or a wrapper around it) record when the
  classification job actually finishes (e.g. set a `finished` event after
  `gate.wait()` returns and the fake returns).
- In the `finally` block, wait for that `finished` event (bounded timeout)
  instead of / in addition to `not self.chat_consumer.is_running`.
- Only then assert on `read_events`.

Important: the assertion's intent is "the event is still queued for
restart" — i.e. the consumer died before acking. Do NOT weaken the
assertion (e.g. by reading with `after_seq=0` to bypass the cursor) — that
changes what the test proves. The fix must make the timing deterministic:
the abandoned thread's ack must not be able to land between the gate and
the assertion. If the abandoned thread will always ack once it finishes
(the job completed successfully), then the test's premise needs rethinking:
the scenario it wants to prove is "shutdown mid-classification leaves the
job retryable" — the retryability comes from the claim guard plus the
un-acked event. If the job completes before shutdown, the event IS acked
and the premise doesn't hold. Read the test's docstring and the sibling
test `test_shutdown_with_queued_job_leaves_event_unacked` carefully, and
restructure so the shutdown genuinely happens while the job is in flight
and the ack cannot complete before the assertion. The blocking fake holds
the thread until `gate.set()` — so the shutdown happens while the job is
blocked; the question is what happens after `gate.set()` releases it.
Consider: keep the job blocked through the assertion (don't set the gate
until after the read_events assertion), or assert before releasing the
gate. Choose whichever preserves the test's stated intent with the fewest
changes.

## Constraints

- Pure test fix: no production code changes unless the diagnosis proves a
  production bug (e.g. `stop()` nulling the thread handle too early is
  arguably fine — it's the documented abandon policy — but if you conclude
  otherwise, justify it in PROGRESS.md).
- Do not weaken, skip, or delete the test. The same assertions must hold.
- Do not add sleeps as "fixes" — the gate must be event-driven.
- Follow AGENTS.md: no goal/file numbers in comments, full suite must pass.

## Verification

1. Run the test module 20 times in a row: `python -m unittest
   ralphman.tests.test_consumer_shutdown_pipeline` — must be 20/20 OK.
2. Run the full suite (`python run_tests.py`) — must pass, including this
   module.
3. Run the module under load if practical (e.g. alongside the full suite)
   to confirm the race window is closed.

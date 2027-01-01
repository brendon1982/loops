# Test wait strategy: block on events, poll only when nothing backs the wait

How the test suite waits, and the rule that decides which mechanism a
wait uses. Companion to `docs/clock-seam.md` (which governs *production*
timing via the injectable clock); this page governs *test-side* waits on
shared buses, queues, and predicates.

## The rule

**If the state a test is waiting for is a published event, block on the
bus/queue — a `queue.get(timeout=...)` read on a subscribed channel.
Poll a predicate only when no event backs the state being waited for.**

Polling an indirect observation (wfile bytes, a `subscriber_count`
spin, a filesystem mtime) when a published event exists is wrong even
when it passes: the poll interval decides detection latency, the
deadline can be burned in full when the event arrives early, and the
subscribe-then-poll window races any publish that lands between client
start and first poll. A blocking read has none of those problems — it
returns the moment the event lands, with the timeout as a safety
deadline rather than the normal exit.

Conversely, a predicate with no backing publish ("the card's column
became failed" with no event emitted, a settle-window absence-proof)
has nothing to block on; a bounded poll loop is the honest mechanism
there. Do not manufacture a fake event just to block.

## The two homes

Both shared helpers live in `src/ralphman/tests/` and are the *only* places
these wait patterns should be implemented. New call sites import them;
they never re-invent a wait loop.

### `event_wait_helpers.py` — event-correlated waits

- `subscribe_with_queue(channel, cleanup)` — subscribe a
  `queue.Queue` to an event-bus channel *and* hand it back in one
  call, with cleanup registered. The test can block on events from the
  instant it attaches its client, so the subscribe-time race disappears.
- `collect_events_until(queue_, timeout, expected=None)` — the bounded
  blocking read. With `expected`, each event is a `queue.get` that
  returns as soon as the expected count arrives; without a count, reads
  block until the queue stays quiet for a settle window
  (`SETTLE_SECONDS`), then drains. `timeout` is always the overall
  deadline — generous, because it is a ceiling, not the cost.
- `wait_for_frames(wfile, tags, timeout)` — the one allowed short poll,
  and only for what has no event behind it: the SSE handler thread's
  frame-write latency *after* the queue read. The bus fan-out completes
  before the handler writes bytes, so the queue read alone would race
  the stream assertion.

### `waiting.py` — predicate polls

`poll_until` / `wait_until`: deadline + sleep + predicate check. Used
for the no-event predicates above and for helper-internal idle loops.

## Timing discipline

Converted waits are deterministic, not shorter fixed sleeps: a
blocking read with a generous timeout (typically 5-10 s) that exits as
soon as the expected publishes arrive. Fixed sleeps remain only where
the test deliberately proves an *absence* (nothing was published in
window N) — that wait has no event to block on by definition.

## Measured runtime win

Per-test wall-clock sums (`investigations/python-profiling/
per_test_single.py`, one module per subprocess) before vs after the
conversion, measured on the same machine:

| Module | Before | After |
|---|---|---|
| `test_board_sse` (13 tests) | 3.50 s | 3.55 s |
| `test_board_live_updates` (3 tests) | 0.65 s | 0.66 s |
| `test_board_api_history` (5 tests) | 0.84 s | 0.81 s |
| `test_scheduler` (23 tests) | 2.50 s | 2.15 s |
| `test_scheduler_crash_stamp` (4 tests) | 0.73 s | 0.63 s |

The scheduler modules — whose board-event collection previously burned
settle windows on already-quiet queues — are the measurable win. The
SSE modules were already bounded by thread startup rather than wait
loops, so their totals are flat; the conversion there bought
determinism (early return, no poll-latency race), not wall time.

See also: `docs/clock-seam.md` (production timing seam and its
guardrail), `docs/test-db-templates.md` (companion test-speed work).
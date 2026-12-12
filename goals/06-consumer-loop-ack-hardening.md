# Consumer loop durability: ack and dead-letter failures must not kill the thread

The durable-queue consumers (chat consumer, watch dispatcher, pipeline
consumer) share `ralphman/consumer_loop.py` `consume_rows`. Its per-row
`try/except` covers the handler, but the bookkeeping calls — `log.ack`
on handled/ignored rows, and `_dead_letter` (which itself calls
`log.dead_letter` then `log.ack`) on exhausted rows — sit outside any
protection. A transient SQLite failure in either call (the observed
`sqlite3.OperationalError: disk I/O error` during `log.ack`) escapes
`consume_rows`, propagates through `_work_once` into
`ThreadedService._run`, and — because the per-pass `except` there only
catches `Exception` and the escape happens at the loop level — kills
the consumer thread permanently. Nothing ever restarts it: the cursor
freezes, every queued job (e.g. `chat.classify`) goes unread forever,
and the failure is silent to the user.

## 1. Harden `consume_rows` bookkeeping

Wrap the ack and dead-letter bookkeeping so a raising `log.ack` /
`log.dead_letter` is treated as a pass-level failure, not a thread
killer:

- An ack failure on a handled/ignored row: log at error with the
  consumer, seq, and channel (`exc_info=True`), count the row as
  failed (it will be re-read on the next pass — at-least-once is the
  documented contract, and every handler is idempotent by design), and
  continue with the next row.
- A dead-letter write failure: `_dead_letter` already re-raises so the
  pass fails loudly; keep that, but the raise must be caught at the
  `consume_rows` level (or by the caller) so the thread survives and
  retries the row on the next pass. The cursor has not advanced past
  the row, so no row is lost.
- The row loop must never let a single bad bookkeeping call abort the
  remaining rows of the same pass.

## 2. Keep `ThreadedService._run`'s survival policy honest

The docstring promises "a poisoned event must not wedge the consumer",
but a `BaseException` (or any escape from the per-pass `except
Exception`) kills the thread with only a critical log. Decide and
implement one of:

- (a) catch `BaseException` per pass (log critical, keep looping)
  except when the stop event is set — the thread only dies on stop; or
- (b) keep the fatal-exit behavior but pair it with the liveness
  watchdog (separate goal) so a dead thread is always revived.

Either way, document the chosen policy in the docstring so the
contract matches the code.

## 3. Audit the handlers' own escape paths

`_handle_event` / `_evaluate_event` in the three consumers catch
`Exception` around the work call, but code outside those try blocks
(e.g. `row.get("channel")` before the try in the dispatcher, the
`failures` dict bookkeeping in `consume_rows`) can still raise. Sweep
the three consumers and `consume_rows` for any statement that can
raise outside a protected region and either protect it or prove it
cannot raise.

## Tests

- A fake log whose `ack` raises on a specific seq: the row is not
  lost, the thread survives, the next pass re-reads and re-acks it.
- A fake log whose `dead_letter` raises: the row is retried, the
  thread survives, the dead letter lands on a later pass when the
  store recovers.
- A handler that raises `BaseException` (e.g. a custom
  `KeyboardInterrupt`-like class): per the chosen policy in section 2,
  either the thread survives or the watchdog revives it — assert the
  chosen behavior.
- Existing consumer tests must keep passing unchanged in count.

## Dependencies

None. This is the foundation the watchdog goal builds on.
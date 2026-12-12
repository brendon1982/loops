# Consumer loop durability — COMPLETE

## What was done

### 1. `consume_rows` bookkeeping hardened (`ralphman/consumer_loop.py`)
- `log.ack` on handled/ignored rows is wrapped: a raising ack is logged
  at error with consumer, seq, and channel (`exc_info=True`), the row
  counts as failed (cursor has not advanced; next pass re-reads and
  re-acks — at-least-once, handlers idempotent), and the remaining rows
  of the same pass still run.
- Dead-letter write failure: `_dead_letter` still logs and re-raises
  (pass fails loudly), but the raise is caught at the `consume_rows`
  level — the row stays un-acked and un-parked, the failure budget
  stays, and the next pass retries; the dead letter lands when the
  store recovers. Nothing is lost.
- Belt-and-braces outer `except Exception` per row: no single bad
  bookkeeping call can abort the remaining rows of a pass.

### 2. `ThreadedService._run` survival policy (`ralphman/threaded_service.py`)
- Chose policy (a): catch `BaseException` per pass — log critical, keep
  looping; the thread only dies on stop. The docstring documents the
  policy so the contract matches the code.

### 3. Handler escape-path audit
- `watch_dispatcher/core.py::_evaluate_event`: the `row.get("channel")`
  read now sits inside the guarded region (documented).
- `chat_consumer.py` / `pipeline_consumer.py::_handle_event`: decode is
  guarded (`ContractError` → ignored), the work call is guarded
  (`Exception` → failed); nothing else in the handlers can raise
  outside a protected region.
- `consume_rows`: the whole per-row body is guarded.

## Tests
- New `ralphman/tests/test_consumer_bookkeeping_durability.py` (9
  tests): ack failure (row not lost, next pass re-acks, remaining rows
  unaffected, error log with consumer/seq/channel), dead-letter failure
  (retry, park lands on recovery, follow-up ack failure also retries),
  BaseException escape (thread survives, critical log, stop still ends
  the thread, end-to-end chat consumer thread survival).
- Fixed two bugs in the new test file this iteration: pass 2 never
  cleared `fail_ack_on` (and the expected ack order was wrong — rows
  process in order, so `[2, 1, 2]`), and the end-to-end test's db was
  missing the schema migration before `publish`.
- Verified: durability suite 9/9 OK; existing consumer suites
  (ack_contract, threaded_service_lifecycle, watch_dispatcher,
  consumer_shutdown_dispatcher/paths/pipeline) 37/37 OK, unchanged.

## Verification commands
```
cd ralphman && python -m unittest tests.test_consumer_bookkeeping_durability
cd ralphman && python -m unittest tests.test_consumer_ack_contract tests.test_threaded_service_lifecycle tests.test_watch_dispatcher tests.test_consumer_shutdown_dispatcher tests.test_consumer_shutdown_paths tests.test_consumer_shutdown_pipeline
```
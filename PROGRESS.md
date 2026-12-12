# Goal 85 progress

## Done (previous iterations)
- Migration 14 (`board_schema_migrations.py`): `events_log.type` column
  (additive, existing rows NULL) + `dead_letter` table + index.
- Store (`events_log/store.py`): `publish` writes the `type` column;
  `read_events` returns a `type` key (column, falling back to
  `payload["type"]`); new `dead_letter()` / `dead_letters()`.
- Shared loop (`ralphman/consumer_loop.py`): `consume_rows` with
  HANDLED/IGNORED/FAILED outcomes, `MAX_FAILURES = 5`, dead-letter +
  ack past the bound, warning log (goal 77).
- Consumers (`watch_dispatcher/core.py`, `chat_consumer.py`,
  `pipeline_consumer.py`) return outcomes and use `consume_rows`.
- Existing tests updated (not weakened): migration version 13 → 14,
  fresh-build column/table assertions, `rows[0]["type"]` assertions.

## Done this iteration
1. **Ran the targeted suites** — fixed three column-order assertions
   (ALTER TABLE appends `type` last, so the real order is
   `seq, channel, payload, created, type`) in `test_events_log.py`,
   `test_board_migrations_upgrade.py`, `test_board_migrations_upgrade_late.py`.
   Then ran: test_events_log, test_board_migrations_upgrade(_late),
   test_board_migrations_goal_registration, test_watch_dispatcher,
   test_chat_classifier, test_module_split, test_consumer_shutdown_dispatcher
   → **70 tests, all OK**.
2. **New test file** `ralphman/tests/test_consumer_ack_contract.py`
   (12 tests): parity (type readable without payload; pre-migration
   NULL row → None, no crash; stamped-payload fallback), ack contract
   on `consume_rows` with a fake log (ignored acked; failed not acked;
   dead-letter past the bound; raising handler = failed; budget reset
   on success), chat-consumer end-to-end (poison row retried then
   dead-lettered; ignored row acked), and v13 → v14 step-up with old
   rows intact and consumers still working.
   - Fixed test bugs: `migrations.connect` is autocommit (removed
     stray `COMMIT` calls); `classify_fn` seam signature is
     `(store, chat_id, settings)` and the store needs
     `claim_classification`.

## Done this iteration (final)
1. **Fixed the blocker**: `consume_rows` now uses a module-level
   `_failures: dict` keyed `(consumer, seq)` so the failure budget
   survives across passes; entries are popped on ack/dead-letter so
   the dict stays bounded. Docstring updated.
2. **Test isolation**: `ConsumeRowsTests` clears `consumer_loop._failures`
   in setUp/tearDown (the budget is now shared module state).
3. `test_consumer_ack_contract` → 12/12 OK; targeted suites → 70 OK.
4. Added `consumer_loop` to `test_module_split.py` (import +
   `test_consumer_loop` name check) → 15 OK.
5. Full suite via `run_tests.py`: **VERDICT: PASS** — python 149
   modules / 1926 tests / 0 failures; js 18 files / 0 failed.
6. All touched files under the 500-line limit (largest:
   `events_log/store.py` 428).
7. Committed.

Goal 85 complete: durable rows carry the event type (parity), and the
consumer contract acks only on handled/ignored with a bounded retry
then dead-letter (goal 77 warning log).

## Notes / gotchas
- `test_consumer_shutdown_dispatcher.py` passes (None outcome treated
  as non-failed).
- `test_chat_classifier.py` calls `_handle_event` directly — fine.
- All touched files are under the 500-line limit.
- `migrations.connect()` returns an autocommit connection — do not
  issue explicit `COMMIT` in tests.
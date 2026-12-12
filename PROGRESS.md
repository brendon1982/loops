# Progress: stuck-chat recovery — COMPLETE

## Iteration 3 — fixture fix applied; all tests pass; committed

### What was done this iteration

1. Applied the fixture fix to `test_sweep_recovers_mixed_catalogue` in
   `ralphman/tests/test_chat_classifier_sweep.py`: the four chats are now
   created explicitly (`claimed`, `unread`, `renamed`, `empty`), with a
   message added only to the first three. The `empty` chat genuinely has
   no messages, so the sweep correctly skips it. The `lost` chat
   (default title, no job published) was kept — it is a valid recovery
   scenario and the earlier flip-flopping was caused by the empty-chat
   bug, not by lost-publish recovery.
2. `python -m unittest ralphman.tests.test_chat_classifier_sweep -v` →
   10/10 OK.
3. Narrow suites (`test_chat_classifier`, `test_chat_classifier_logging`,
   `test_consumer_watchdog`, `test_chat_classifier_sweep`) → 33 tests OK.
4. Full `python run_tests.py` → VERDICT: PASS (python: 160 modules,
   2020 tests, 0 failures; js: 19 files, 0 failed).
5. Committed all changes.

### Final implementation summary (goal fully achieved)

- `chat_classifier.sweep_stuck_chats(store, event_log=None)` — bounded
  one-pass sweep; releases claim + re-enqueues for claimed-but-untitled
  chats; re-enqueues unclaimed chats only when no unread job exists above
  the consumer cursor (`_unread_job_exists`, bounded 500-row read-only
  read); skips non-default titles and message-less chats; idempotent;
  returns recovered chat ids.
- `consumer_watchdog.run_stuck_chat_sweep()` + `ConsumerWatchdog._work_once`
  runs the sweep every interval (decision: timer, not restart path —
  documented in the module docstring).
- `scheduler_service.run_stuck_chat_sweep()` called once in `server.py`
  right after `run_watchdog_pass()` (startup sweep).
- `chat_api.py` turn worker's `except` around `maybe_classify_chat` now
  logs via `logger.error(..., exc_info=True)` instead of a stderr print.

### Test coverage vs. goal requirements

- Claimed-but-untitled chat recovered (claim released, job re-enqueued,
  live consumer renames it): `test_claimed_but_untitled_chat_is_recovered_and_renamed`.
- Unread job left alone: `test_unclaimed_chat_with_unread_job_is_left_alone`.
- Non-default title never touched: `test_manually_renamed_chat_is_never_touched`.
- Idempotency: `test_sweep_is_idempotent`, `test_sweep_is_idempotent_for_lost_publish`.
- Watchdog wiring: `test_watchdog_timer_sweep_recovers_stuck_chat`,
  `test_watchdog_work_once_runs_the_sweep`.
- Mixed catalogue: `test_sweep_recovers_mixed_catalogue`.
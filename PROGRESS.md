# Progress — Goal 82 (board-channel payload has no `type`)

## Status: COMPLETE — fix implemented, verified, committed

## What was done

1. **`ralphman/board_api/_common.py::_publish_board`** — shallow-copies the
   payload and `setdefault("type", event_type)` before publishing (caller's
   dict untouched; `_publish_pipeline`'s pre-set `type` kept).
2. **`ralphman/scheduler_publish.py`** (new, 45 lines) — `publish_card_moved`
   extracted from `scheduler.py`; payload is now
   `{"card": card, "type": "card_moved"}`; the bare `except: pass` now logs
   a warning (goal 77 discipline).
3. **`ralphman/scheduler.py`** — old `publish_card_moved` removed; re-exports
   `from scheduler_publish import publish_card_moved  # noqa: F401`.
   Comment collapsed to one line so the file is 499 lines (guardrail counts
   501 before the trim because of the missing trailing newline).
4. **Regression test** `test_board_channel_card_moved_fires_subscription` in
   `ralphman/tests/test_watch_dispatcher.py` — publishes via the real
   producer path after moving the card to `done`; asserts fired +
   `resume_calls == [chat_id]`. Verified it FAILS against unfixed
   `_common.py` and passes with the fix.
5. **`ralphman/tests/test_events_log.py`** — updated the
   `test_publish_board_writes_durable_row_and_fans_out` assertion to the new
   stamped payload shape `{"cardId": "c1", "type": "card_moved"}` (the old
   assertion encoded the bug; the durable row now carries the type by
   design).

## Verification

- `tests/test_file_size_guardrail` (repo-root `tests/`): OK.
- `test_watch_dispatcher` 12/12, `test_events_log`, `test_scheduler`,
  `test_scheduler_crash_stamp`, `test_subsystem_crash_logging`: OK.
- Full suite (`ralphman/tests`, 866 tests): the only failures are
  `test_coordinator_recovery.PipelineEventPublishTest` and
  `test_sse.SSEHandlerTest.test_chat_connection_receives_no_board_events` —
  both **pre-existing on the stashed baseline** (verified via `git stash -u`
  full-suite run) and order-dependent (pass in isolation). Not caused by
  this change.
- `test_board_live_updates` passes in isolation (3/3); its subscriber-count
  failures in combined runs are the same pre-existing bus-state leak.

## Commit

Committed with a message naming the payload-shape mismatch.
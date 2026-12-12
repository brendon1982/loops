# Progress — post-Goal-18/19 cleanup

## State

Goals 18 (watch parking) and 19 (cancel-watch + chat-level stop) are both
committed and complete (commits `71768bf` and `7a97cbf`). The working tree
had drifted: GOAL.md/PROGRESS.md/goals files were stale copies of the
Goal-19 state. Restored them with `git checkout -- GOAL.md PROGRESS.md
goals/goal-18-watch-parking.md` so the tree matches HEAD.

## This iteration — guardrail fixes (uncommitted)

Full suite run found 3 failures (one flaky, two real):

1. **`tests/test_comment_reference_guardrail` — FIXED.** 35 "goal 19"
   references in comments/docstrings (introduced by the Goal 19 commit,
   which violated the repo's own no-goal-numbers-in-comments rule).
   Rewrote all 35 across 16 files, dropping the number and keeping the
   intent: `ralphman/{board/db.py, chat_api.py, chat_api_routes.py,
   turns.py, migrations/chat_migrations.py, chats/store.py,
   watch_dispatcher/delivery.py, watch_dispatcher/evaluation.py}`,
   `ralphman/static/js/{api.js, chat-stream.js, chat.js, events.js}`,
   `ralphman/tests/{chat_endpoints_helpers.py, consumer_shutdown_helpers.py,
   test_chat_endpoints_watch.py, test_chats_store.py,
   test_watch_dispatcher_stop.py, watch_dispatcher_helpers.py}`.
   Guardrail now passes.
2. **`tests/test_file_size_guardrail` — NOT YET FIXED.** Three files
   exceed the 500-line limit:
   - `ralphman/chat_api.py`: 571 lines
   - `ralphman/tests/test_chats_store.py`: 521 lines
   - `ralphman/chats/store.py`: 515 lines
3. **`ralphman/tests/test_coordinator_scheduling`** — flaky under
   parallel load; passes in isolation and on the second full run.

## This iteration (continued) — splits landed (uncommitted)

1. **`chats/store.py` (515 → 481): DONE.** Extracted the stop-flag
   methods (`set_stop_flag`/`clear_stop_flag`/`is_stop_set`) into a new
   `chats/stop_flags.py` `StopFlagOperations` mixin, mixed into
   `ChatStore` alongside `MessageOperations`/`CompactionOperations`.
2. **`tests/test_chats_store.py` (521 → 254): DONE.** Moved the seven
   migration tests (fresh-store versions, eager catalogue migration,
   old-code catalogue/chat upgrades, v2 position backfill, v3
   stop-flag table, stop-flag round-trip) verbatim into a new
   `tests/test_chats_store_migrations.py` (302 lines) sharing
   `chats_helpers.py`; trimmed the now-unused imports/docstring in the
   original. `python -m unittest ralphman.tests.test_chats_store
   ralphman.tests.test_chats_store_migrations` → 34 tests OK.
3. **`chat_api.py` (571): NOT YET SPLIT** — the remaining offender.

## This iteration (continued) — chat_api split landed (uncommitted)

3. **`chat_api.py` (571 → 280): DONE.** Split per the plan:
   - New `chat_api_turns.py` (237 lines): `send_chat_message`,
     `resume_chat_turn`, `stop_chat_turn`, plus shared turn-runner
     plumbing factored out of the duplicated kwargs blocks
     (`_run_engine_turn`, `_handle_turn_error`).
   - New `chat_api_watch.py` (105 lines): `cancel_watch`,
     `_reject_if_watch_pending`.
   - `chat_api.py` keeps the catalogue helpers, `rename_chat`,
     `reorder_chat`, `delete_chat`, `_decorate_chat_state`,
     `_mark_compacted_messages`, `_latest_context_usage`,
     `_detect_chat_shell`, `get_settings`, `TurnBusyError`,
     `CHATS_CHANNEL`, and the patched seams (`chat_engine`,
     `turn_manager_module`, `event_bus_module`, `paths`).
   - Re-export ordering: the siblings import the shared helpers from
     `chat_api`, so `chat_api` re-exports the moved names at the
     *bottom* of the file (watch module first — it owns
     `_reject_if_watch_pending`, which the turns module needs).
     `chat_api.send_chat_message is chat_api_turns.send_chat_message`
     etc. verified; `test_module_split.test_chat_api` green.

## Verification

Full suite (`python run_tests.py`): **PASS** — 164 modules, 2064
tests, 0 failures; JS 19 files, 0 failed. The previously flaky
`test_coordinator_scheduling` passed in this run. All file-size
guardrail offenders are now under 500 lines.

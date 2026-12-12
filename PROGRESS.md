# Progress — Goal 83 (scheduler lifecycle moves publish goal.transition)

## Status: COMPLETE

## Changes

1. **`ralphman/scheduler_publish.py`** (45 → 72 lines):
   `publish_card_moved` now also calls a new `_publish_goal_transition`
   helper after the board-channel publish. The helper mirrors
   `board_api/_common.py`: best-effort `events_log.publish_transition(
   events_log.GOAL_TRANSITION_TOPIC, {"cardId": card_id})`, failure
   logged at debug (goal 77 discipline; the sweep backstop covers a
   lost publish). Every lifecycle site (`_run_card` wip + terminal
   moves, the outer crash guard, `recover`) already goes through this
   helper, so no call-site changes were needed and there is no
   double-publish. `scheduler.py` untouched (stays at 499 lines).

2. **`ralphman/tests/scheduler_helpers.py`** (146 → 153 lines):
   added `subscribe_topic(topic)` — bus subscription on a durable topic
   channel (e.g. `goal.transition`), same pattern as `subscribe_board`.

3. **`ralphman/tests/test_scheduler.py`** (453 → 463 lines):
   extended `test_lifecycle_moves_publish_card_moved_on_board_channel`
   (renamed `..._and_goal_transition`): subscribes to the
   `GOAL_TRANSITION_TOPIC` bus channel and asserts one transition row
   per lifecycle move (wip + terminal per card = 6 rows for 3 cards),
   each carrying the card id.

4. **`ralphman/tests/test_watch_dispatcher.py`** (466 → 494 lines):
   added `test_scheduler_done_move_fires_subscription_via_hook_path` —
   a real `Scheduler` + `FakeRunner` drives a card to `done`; one
   synchronous `consume_once()` pass fires the pending `goal`/`done`
   subscription through the hook path (no `sweep()` call), and the
   resume fake is invoked.

## Verification

- `python -m unittest ralphman.tests.test_scheduler` — 23 tests OK.
- `python -m unittest ralphman.tests.test_watch_dispatcher` — 13 tests OK.
- Full suite (`python run_tests.py`): 147 modules, 1911 tests, 0
  failures; js 18 files, 0 failed. (One flaky `test_board_sse` failure
  on the first full-suite run did not reproduce standalone or on
  rerun; unrelated to these changes.)
- All touched files under the 500-line limit.
- Sweep backstop untouched; no existing tests deleted or weakened.
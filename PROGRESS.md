# Progress — Goal 21: needs_attention flag must block the queue

## Done

1. **Fix in `ralphman/coordinator.py::Coordinator.card_eligible`**:
   the eligibility loop now also returns False when any feature has
   `needs_attention` set (in addition to the existing
   `attention`/`reviewing` status block). Plain cards (no
   `feature_id`) keep today's behaviour: always eligible. The halt
   lifts automatically because `refresh_attention` clears the flag
   once no `failed` cards remain — no manual unblocking action.

2. **Docstrings updated**: the module docstring's eligibility section
   and `card_eligible`'s docstring now state the flag-blocking rule
   (and that the halt lifts with the flag).

3. **UI verification (read-only, no changes)**: the feature card
   already renders a "⚠ needs attention" badge whenever
   `needs_attention` is set (`ralphman/static/js/board.js`, feature
   card render), and the feature dialog's attention block explains
   the failed goals and how to resolve them. The queue halt is
   visible enough via the badge; no UI addition made.

4. **Tests added** (`ralphman/tests/test_coordinator.py`):
   - `test_needs_attention_flag_blocks_the_whole_queue` — flagged
     feature's own goal and another feature's goal are ineligible;
     plain cards stay eligible.
   - `test_halt_lifts_when_flag_clears` — after the failed card is
     moved out of `failed` and `refresh_attention` clears the flag,
     `card_eligible` returns True again.
   - `test_failed_goal_halts_queue_until_flag_clears` (integration,
     scheduler with coordinator hooks wired) — goal 1 fails → goal 2
     of the same feature does NOT start while the flag is set; after
     the user resolves the failed card the queue drains and goal 2
     runs.

## Verification

- `python -m unittest ralphman.tests.test_coordinator` — 23 tests OK.
- `python run_tests.py` — 11/11 test files passed (one earlier run
  flaked on `test_board_sse` under parallel load; it passes
  standalone and on re-run — unrelated to this change).

## Notes

- The integration test asserts `calls[:2] == [card1, card2]`: after
  goal 2 completes, the resolved card1 (re-queued at the end of the
  column) may be re-picked before `stop()` lands, so only the first
  two calls are asserted.
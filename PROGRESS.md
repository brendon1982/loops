# Progress

## Goal 22: wip-move guard in the `goal_move` tool — DONE (uncommitted)

Chose **Option A** (store-level guard) after investigating callers of
`store.move_card`:

- Scheduler moves cards in/out of wip via `move_card` with reasons
  `scheduler`, `recovery`, `stop` (scheduler.py:192, 261, 335, 414, 423, 433).
- The HTTP endpoint (`ralphman/board_api/cards.py`) and the tool
  (`tools/goal_tools.py`) are the only manual callers, both with
  reason `user`.
- No other production callers (loop/coordinator never call `move_card`).

### Changes

- `ralphman/board/cards.py`: `move_card` now raises `ValueError` when the
  card is in `wip` and the reason is not one of
  `_SCHEDULER_REASONS = ("scheduler", "recovery", "stop")`. Message keeps
  the API's prefix ("A wip card cannot be moved manually; ...") so the
  routes.py 409 mapping still matches, and adds "Stop the goal first
  (goal_stop) before moving it."
- `tools/goal_tools.py`: `goal_move` docstring documents the guard (the
  store's ValueError already degrades to an `error:` tool result via
  `_error`).
- `tools/goal_specs.py`: `goal_move` tool description mentions the wip
  guard and `goal_stop`.
- Tests added:
  - `tools/test_goal_tools.py` GoalMoveTests:
    `test_moving_wip_goal_is_error_and_column_unchanged`.
  - `ralphman/tests/test_board_cards.py`:
    `test_manual_move_of_wip_card_raises`,
    `test_scheduler_reasons_may_move_wip_card`.

### Verification

- `python -m unittest tools.test_goal_tools ralphman.tests.test_board_cards`
  — 76 tests OK.
- Full suite `python run_tests.py --python-only` — PASS (2156 tests).
  One earlier run showed `test_consumer_shutdown_dispatcher` failing; it
  passes in isolation and on a full re-run (suspected timing flake under
  parallel load; not related to the guard — the module moves cards with
  reason `scheduler`/`done`, which the guard allows).
- API 409 test (`test_move_wip_card_is_409`) still passes: the endpoint's
  own check fires first with the same message prefix.

### Next step

Commit everything with a descriptive message, then output COMPLETE.
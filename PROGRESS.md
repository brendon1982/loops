# Progress — Goal 50: goal dialog edit form (toggle bug + 1:1 field mapping)

## Status: COMPLETE

### Bug 1 — re-opening the edit form lost the goal text
- `toggleEdit()` in `ralphman/static/js/board-goal-dialog.js` now renders
  from `state.goalDetailCard` (the full card `open()` fetched via
  `api.getCard`, including `goal`), instead of `shared.findGoalCard`
  (the board list card, which has only title/description).
- Module header comment updated: the dialog no longer depends on
  `shared.findGoalCard`.

### Bug 2 — textarea merged title + body
- `renderGoalEditForm` now fills the textarea with `goal.body` only;
  the title lives solely in the Title input.
- `saveEdit()` sends `goal: el.goalEditGoal.value` — now the body alone.
- Server write path (`ralphman/board_api/goal_db.py::_write_goal_text`)
  stores the incoming text verbatim as the goal row's body (no more
  first-line splitting); the title still comes from the card title.
  Parameter renamed `goal_text` -> `body`, docstring updated.
- `create_board_card` / `update_board_card` docstrings in
  `ralphman/board_api/cards.py` updated: `goal_text` means the goal
  body alone on both POST and PUT.

### Tests
- `ralphman/tests/board-goal-dialog.test.js`:
  - "opening a backlog goal shows the edit form with its values" now
    expects the textarea to be `"Do the thing."` (body only).
  - New test "re-opening the edit form keeps the full goal body":
    Edit (closes) -> Edit (re-opens) -> textarea still has the body.
  - Save-path test now expects the PUT payload `goal: "Do the thing."`.
- `ralphman/tests/test_board_api_cards.py`:
  - GET test: goal body is stored verbatim (`"First line\nSecond line"`).
  - PUT test: sends body-only goal text, expects it stored verbatim.

### Verification
- `node ralphman/tests/run-all.js`: 18/18 files passed, 0 failed.
- `python run_tests.py ralphman`: VERDICT PASS — 84 modules, 890 tests,
  0 failures (includes the JS suite).
- No new Python files; no file exceeds 500 lines.
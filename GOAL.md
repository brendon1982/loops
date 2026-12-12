# Goal 50: Fix the goal dialog edit form (toggle bug + 1:1 field mapping)

Two related bugs in the goal dialog's inline edit form
(`ralphman/static/js/board-goal-dialog.js`, markup in
`ralphman/static/partials/view-board.html`). Both were found in a UX
review; the form is currently incoherent.

## Bug 1: re-opening the edit form loses the goal text

`toggleEdit()` rebuilds the form from `shared.findGoalCard(...)`, which
returns the **board list card** (only `title` and `description` — see
`_CARD_FIELDS` in `ralphman/board/_common.py`). The goal text
(`card.goal`) is attached only by the single-card endpoint
`get_board_card` (`ralphman/board_api/cards.py`). So after the user
closes and re-opens the edit form, `renderGoalEditForm` falls back to
`card.title` and the textarea contains **just the title** — the body is
silently lost (and would be lost on save).

Fix: cache the full card fetched by `open()` in module state (e.g.
`state.editCard`) and have `toggleEdit()` render from that cached card
instead of `findGoalCard`. The cache is already effectively present as
`state.goalDetailCard` (set in `open()` from the same fetch) — reuse it
or add a dedicated field; either way the form must always be populated
from the full card (title, description, goal), never from the list card.

## Bug 2: the goal textarea merges title + body

`renderGoalEditForm` fills the textarea with
`goal.title + "\n" + goal.body`, but the server's `_write_goal_text`
(`ralphman/board_api/goal_db.py`) **discards the textarea's first line**
and uses the Title input's value as the goal row's title. The title is
therefore editable in two places, and editing the textarea's first line
silently does nothing.

Fix: the textarea must hold **only the goal body** (`goal.body`), one
field per DB column, no merging. `saveEdit()` sends `goal:
el.goalEditGoal.value` — after this change the server receives the body
alone. Check `update_board_card` / `_write_goal_text` in
`ralphman/board_api/cards.py` + `goal_db.py`: they currently split the
incoming goal text into first-line-title + rest-body. With the UI now
sending body-only, adjust the write path so the body is stored as the
body (the title still comes from the Title input). Keep the API
contract explicit — if you change what `goal_text` means on PUT, update
the docstring and any callers/tests.

## Tests

Update `ralphman/tests/board-goal-dialog.test.js`:

- The test "opening a backlog goal shows the edit form with its values"
  currently expects the textarea to be `"Backlog goal\nDo the thing."`
  — change it to expect the body only (`"Do the thing."`).
- Add a test: open a backlog goal, click Edit (closes), click Edit
  again (re-opens) — the textarea must still contain the full body, not
  just the title.
- Add/adjust a test for the save path so the PUT payload carries the
  body-only goal text.

## Constraints

- Do not change the Events/History tabs or the read-only Goal-tab
  blocks (goal 51 covers those).
- Run the JS board tests (`ralphman/tests/board-goal-dialog.test.js`
  and the full JS suite via the project runner) and the full Python
  suite before completing.
- No new Python file may exceed 500 lines (AGENTS.md).
# Goal 52: Remove the dead "system prompt" expander from the goal dialog

The Goal tab renders a collapsed `<details>` ("Show system prompt")
bound to `card.goal.prompt` — the per-card `prompt` column in each goal
DB. This is **dead code end to end**:

- The server always writes the column as empty string
  (`_write_goal_text` in `ralphman/board_api/goal_db.py` inserts
  `''`), so the block can never show anything but "No system prompt
  recorded."
- The loop never reads it: `loop_runner.py` selects `title, body,
  prompt` but the prompt part is always empty, and the real system
  prompt is assembled at run time by `build_system_prompt`
  (`ralphman/loop/context.py`) from the loop instructions setting,
  project guidance, the goal text and the progress record.

The block misleads users into thinking it maps onto one of the goal
fields. Remove it entirely.

## Remove

- **Markup**: the `<details id="goal-detail-prompt">` element in
  `ralphman/static/partials/view-board.html`.
- **JS**: `renderGoalPrompt` and its call in `renderGoalDetail`, the
  `goalDetailPrompt` / `goalDetailPromptText` entries in the element
  map in `ralphman/static/js/board.js`, the reset line in `sync()`
  (`el.goalDetailPromptText.textContent = ""`), and the fixture
  entries in `ralphman/tests/board-fixtures.js`.
- **CSS**: any `.board-goal-prompt` rules in
  `ralphman/static/css/board.css`.

## Keep (do NOT remove)

- The `prompt` **column** in the goal DB schema and its presence in
  `_read_goal_text` / `loop_runner`'s SELECT. The column is part of the
  stored schema; removing it is a migration and out of scope. Only the
  UI surface goes.
- The loop's system-prompt assembly (`ralphman/loop/context.py`) —
  untouched.

## Tests

- Remove any test asserting the prompt block (search
  `ralphman/tests/board-goal-dialog.test.js` for `prompt` — the
  fixture goal objects include `prompt: ""` keys; those can stay since
  the API still returns the key, but no test may reference the removed
  DOM ids).
- Run the JS board tests and the full suite (Python + JS via the
  project runner) before completing.
- No new Python file may exceed 500 lines (AGENTS.md).
# Goal 52: Remove the dead per-card `prompt` column — full vertical

The per-card `goal.prompt` column is dead code end to end, and the UI
built around it ("Show system prompt" in the goal dialog) actively
misleads users into thinking it maps onto one of the goal fields.
Remove it through the **full vertical**: UI, API, loop runner, and the
goal DB schema.

## Background (why removal is safe)

- The writer always stores `''` (`_write_goal_text` in
  `ralphman/board_api/goal_db.py` inserts `''`), so the column can
  never hold anything.
- The loop never uses it meaningfully: `loop_runner.py` selects
  `title, body, prompt` but the prompt part is always empty. The real
  system prompt is assembled by `build_system_prompt`
  (`ralphman/loop/context.py`) from the instructions (`loop_config` /
  `loopPrompt` setting), project guidance, the goal text and the
  progress record.
- The column was a reserved slot for a possible per-card instructions
  override (goal 18's design record: "deliberately not used here —
  out of scope until actually wanted"). That feature was never built
  and is not wanted now; if it is ever needed, the column can be
  re-added by a new migration. The board is not yet in dev testing, so
  no goal DB holds data worth preserving.

## Remove

1. **UI**: the `<details id="goal-detail-prompt">` element in
   `ralphman/static/partials/view-board.html`; `renderGoalPrompt` and
   its call in `renderGoalDetail`, the `goalDetailPrompt` /
   `goalDetailPromptText` entries in the element map in
   `ralphman/static/js/board.js`, the reset line in `sync()`
   (`el.goalDetailPromptText.textContent = ""`), the fixture entries
   in `ralphman/tests/board-fixtures.js`, and any `.board-goal-prompt`
   rules in `ralphman/static/css/board.css`.
2. **API**: drop `prompt` from `_read_goal_text` (return only
   `{title, body}`) and from `_write_goal_text`'s INSERT (the goal
   table write becomes `title, body`). Update the docstrings in
   `ralphman/board_api/goal_db.py` and `ralphman/board_api/cards.py`
   (the "title/body/prompt columns" comment).
3. **Loop runner**: `loop_runner.py`'s `SELECT title, body, prompt`
   becomes `SELECT title, body`; the join logic stays (it already
   filters empty parts).
4. **Schema**: add a new goal-DB migration in
   `ralphman/migrations/goal_migrations.py` that drops the column
   (`ALTER TABLE goal DROP COLUMN prompt` — SQLite supports this since
   3.35; guard for older SQLite if the project's tests suggest it).
   Do NOT edit existing migrations — the log is append-only. Update
   the module docstring's schema description (the "three columns"
   note) to match.

## Keep (do NOT touch)

- The loop's system-prompt assembly (`ralphman/loop/context.py`) and
  the instructions resolution (`resolve_loop_instructions`) —
  untouched.
- The `loop_config` table and its `prompt` column — that is the
  instructions layer, a different thing entirely.

## Tests

- Remove any test asserting the prompt block or the API's `prompt` key
  (search `ralphman/tests/board-goal-dialog.test.js` and the Python
  board tests for `prompt` — fixture goal objects may keep the key
  only if the API still returns it; after this goal it must not).
- Add/adjust a migration test if the project's migration tests cover
  schema shape.
- Run the JS board tests and the full suite (Python + JS via the
  project runner) before completing.
- No new Python file may exceed 500 lines (AGENTS.md).
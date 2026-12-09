# Progress

## Iteration: board tools — core CRUD (GOAL.md)

### Done this iteration

- **`tools/board_tools.py`** (new): the six core board tools as pure
  functions returning result strings — `board_list`, `board_read`,
  `board_create`, `board_update`, `board_delete`, `board_move` — plus
  their `TOOL_SPEC`s (`BOARD_CORE_TOOL_SPECS`) and stdlib-sqlite3 goal
  DB helpers (`read_goal_text` / `write_goal_text`, board_api layout:
  `goal` table, fixed row id 1). All errors are `error: ...` strings.
- **`tools/core.py`**: added `_BOARD_CORE_DISPATCH` table; the board
  dispatch branch now resolves the board path, gets the store via
  `get_board_store` (broken store → `error: ...` result), and calls the
  tool. Unimplemented board names still hit the "not implemented yet"
  branch. `_board_label` now labels `board_create "title"` and
  `board_move <card_id> -> column`.
- **`tools/chat_registry.py`**: `TOOLS = CORE_TOOL_SPECS +
  BOARD_CORE_TOOL_SPECS` (chat-only; loop registry untouched).
- **`tools/test_tools.py`**: updated the placeholder assertions
  ("not implemented yet" → real dispatch on an empty board), the
  registered-tools name lists, and added label tests for
  `board_create` / `board_move`.
- **`tools/test_board_tools.py`** (new): 40 tests covering happy paths,
  backlog-only edit rule, unique-title lookup (0/1/many), invalid
  column / unknown card errors, history survival after delete,
  registry dispatch for all six tools, broken-store degradation, and
  loop-registry invisibility.

### Fixes applied this iteration

- **`board_update` goal-title contract**: when the card `title` is
  edited (even with no goal fields passed), the goal row is rewritten
  with the new card title, keeping the existing body/prompt. The goal
  title follows the card title by default.
- **`test_reorder_within_column`**: corrected the expectations to match
  `BoardStore._position_at` semantics — a slot past the end appends
  after the last card (2.0 → 3.0), and a slot between cards inserts at
  the midpoint (slot 1.5 between 0.0 and 2.0 → 0.75).
- **`test_all_six_dispatch_through_chat_registry`**: replaced the naive
  `assertNotIn("error:", ...)` with `assertFalse(result.startswith("error:"))`
  — `board_read` output legitimately contains `error:` as a record field
  label.

### Final state (verified)

- `python -m unittest tools.test_board_tools` → 40 tests OK.
- `python -m unittest discover -s tools -t .` → 132 tests OK.
- `python run_tests.py --python-only` → all suites PASS (329 tests:
  tests, feeder, tools, ralphman).

### Next step

None — the goal is complete. Commit and finish.

# Goal 52 progress — remove the dead per-card `prompt` column

## Done (previous iterations)

- **API** (`ralphman/board_api/goal_db.py`): `_write_goal_text` INSERT is
  `(id, title, body)`; `_read_goal_text` returns `{title, body}` only.
- **Loop runner** (`ralphman/scheduler_service/loop_runner.py`):
  `SELECT title, body FROM goal WHERE id = 1`.
- **Schema** (`ralphman/migrations/goal_migrations.py`): migration 6
  `drop goal prompt column` (`ALTER TABLE goal DROP COLUMN prompt`,
  guarded for SQLite < 3.35); docstring updated. Existing migrations
  untouched.
- **UI**: `goal-detail-prompt` details block, `renderGoalPrompt`,
  element-map entries, reset line, and `.board-goal-prompt` CSS all
  removed.
- **JS tests**: `prompt` keys removed from fixture goal objects in
  `board-fixtures.js`, `board-pipeline.test.js`, `board-render.test.js`.

## Done this iteration

- `ralphman/tests/board-goal-dialog.test.js`: removed the leftover
  `prompt: ""` key in the progress test and deleted the whole
  "the system prompt renders collapsed inside a disclosure" test.
- `ralphman/tests/test_board_migrations_goal_upgrade.py`: fresh-DB test
  now expects version 6 and goal columns `["id", "title", "body"]`;
  step-up-from-v4 test expects final version 6.
- `ralphman/tests/test_board_search.py`: goal INSERT is now
  `(id, title, body)`.
- Stale comments in `view-board.html` and `board.css` mentioning
  "prompt" in the goal-tab list updated.
- **Chat tools** (found failing in the full suite):
  - `tools/goal_support.py`: `read_goal_text` returns `{title, body}`;
    `write_goal_text(goal_db, title, body)` (no prompt param).
  - `tools/goal_tools.py`: `goal_create`/`goal_update` lost the `prompt`
    parameter; output lines no longer print `prompt:`; docstring updated.
  - `tools/goal_specs.py`: `prompt` removed from the create/update tool
    specs; read description now says "(title/body)".
  - `tools/test_goal_tools.py`: prompt assertions/args removed.
  - `tools/test_board_query.py`, `tools/test_board_search.py`: goal
    INSERTs updated to `(id, title, body)`.
- JS tests: all 18 files pass (`node --test *.test.js` in
  `ralphman/tests/`).

## Done (final iteration)

- **`tools/core/board_dispatch.py`**: removed the `prompt=a.get("prompt")`
  kwargs from the `goal_create` / `goal_update` dispatch lambdas.
- **`ralphman/tests/test_board_migrations_goal_registration.py`**:
  goal schema `latest_version` assertions updated 5 → 6. (The earlier
  import failure was just how I invoked it — the module needs the tests
  dir on `sys.path`, which the project runner provides; it passes under
  `python -m unittest discover -s tests` from `ralphman/`.)
- **`ralphman/tests/test_board_migrations_goal_upgrade.py`**: added
  `test_step_up_from_version_5_drops_prompt_column` — steps a v5 DB up
  to v6 and asserts the `prompt` column is gone and the table is usable.
- Re-ran the previously failing tool modules: 199 tests OK.
- Final sweep: no stray per-card `prompt` references remain (only
  token-usage docs, the append-only migration log, and the
  loop-instructions layer, which is intentionally kept).
- **Full suite green**: `python run_tests.py` → VERDICT: PASS
  (python: 133 modules, 1704 tests, 0 failures; js: 18 files, 0 failed).

## Remaining work

None — goal complete.

## Notes

- SQLite in this environment is 3.53.4, so the DROP COLUMN guard passes.
- `ralphman/data/feeder.log` contains old copies of the code — ignore it.
- `loop_config.prompt` and `ralphman/loop/context.py` are untouched
  (per GOAL.md "Keep" section).
- Workspace changes are uncommitted (per loop rules).
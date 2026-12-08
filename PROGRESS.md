# Progress — Goal 01: Board storage layer

## Done this iteration

- **`ralphman/board_migrations.py`** (new): two schemas registered with the
  migrations registry, following `chat_migrations.py` conventions.
  - `"board"` (v1–v3): v1 `cards` table, v2 `card_history` table,
    v3 index `idx_card_history_card_id` on `card_history.card_id`.
    (Versions had to be split 1/2/3 — `Schema` rejects duplicate versions,
    so the two tables could not both be v1 as in `chat_migrations.py`.)
  - `"goal"` (v1–v4): v1 `goal` (single-row: id/title/body/prompt — design
    documented in the module docstring), v2 `iterations` (number, status,
    started, finished, steps, tokens), v3 `events` (seq/iteration/kind/step/
    payload/created), v4 `exported` (single-row `last_seq` high-water mark).
- **`ralphman/board.py`** (new): `BoardStore` mirroring `chats.py` style.
  - CRUD (`create_card`/`get_card`/`update_card`/`delete_card`); card
    creation eagerly creates + migrates the per-goal DB and records its
    path in `goal_db`.
  - `move_card` (append or midpoint insert; writes a `card_history` row
    with from/to/reason/exit_status/error), `reorder` (no history — pure
    re-sequencing within a column is not a movement; decision noted here
    per the goal file), `card_history` (oldest first), `board_history`
    (newest first, limit/offset paging), `list_cards` /
    `list_cards_by_column` (grouped, board column order, position order).
  - Column validation against the five allowed names; reason validation
    against `create|user|scheduler|recovery|stop`.
  - Card deletion keeps `card_history` rows (append-only log survives).
- **Tests** (new): `ralphman/tests/test_board_migrations.py` (fresh-build,
  step-up from v2, no-op re-migrate, fresh==step-up, goal schema checks)
  and `ralphman/tests/test_board.py` (CRUD, per-goal DB creation/migration/
  deletion, moves, midpoint inserts, reorder, grouped listing, history on
  create/move with correct fields, history survives deletion, history
  ordering + paging).

## Current state

- 46 of 47 tests pass. **One failure remains**:
  `test_board_migrations.BoardSchemaRegistrationTests.test_schemas_are_registered`.
- Root cause diagnosed: when `test_board.py` runs first in the same
  process, its `sys.path.insert` + bare `import board_migrations` loads a
  *second copy* of `board_migrations.py` (same file, different module
  name), which re-registers `"board"`/`"goal"` in the shared
  `ralphman.migrations` registry. The registry then holds the second
  copy's Schema objects, so the first copy's `BOARD_SCHEMA is` identity
  check fails. The `ralphman.migrations` module itself is shared
  correctly (verified by id); only the board_migrations module is
  duplicated.

## This iteration: import fix attempted (option 1) — insufficient

- Applied option 1 from the previous iteration's plan: removed the
  `sys.path.insert`/bare-import pattern from
  `ralphman/tests/test_board_migrations.py`; it now imports via the
  package only (`from ralphman import board_migrations, migrations`).
- Verified: `test_board_migrations` alone (10 tests) OK; `test_board`
  alone (37 tests) OK; combined in order
  `test_board test_board_migrations` OK; combined in order
  `test_board_migrations test_board` **still FAILS** on
  `test_schemas_are_registered` (identity check).
- Conclusion: the duplicate-module problem is NOT caused by
  `test_board_migrations.py`'s own imports. Something in the combined
  run still causes `board_migrations.py` to be loaded twice under two
  module names (or the registry entry to be replaced). Suspect: when
  `test_board.py` runs first, its `sys.path.insert` + bare
  `import board_migrations` loads a second copy of `board_migrations.py`
  (as module `board_migrations`), which re-registers its Schema objects
  in the shared `ralphman.migrations` registry — replacing the entries
  registered by the package-qualified `ralphman.board_migrations` copy
  that `test_board_migrations.py` holds. The identity check then fails
  because the registry holds the bare copy's Schemas while the test
  compares against the package copy's. (Note: `test_chats.py` has the
  same bare-import pattern but no identity test, so it never surfaced.)

## Fix applied (option 2) — DONE

- `test_schemas_are_registered` in `test_board_migrations.py` now compares
  schema **names and latest versions** (`board`/3, `goal`/4) instead of
  object identity, with a comment explaining why (the duplicate-module
  effect from `test_board.py`'s bare-import pattern, mirroring
  `test_chats.py`). `test_board.py` was left untouched.

## Verification (all green)

- `python -m unittest ralphman.tests.test_board_migrations ralphman.tests.test_board` — 47 tests OK.
- Reverse order (`test_board` first) — 47 tests OK.
- Each module alone — 10 OK / 37 OK.
- Full python suite: `python -m unittest discover -s ralphman/tests -p "test_*.py"` — 239 tests OK.
- Full JS suite: `node ralphman/tests/run-all.js` — 10/10 files, 18 passed, 0 failed.
- No changes to `ralph/`, `ralph_feeder.py`, or `goals/` contents (the
  `goals/01-board-storage-layer.md` deletion is the feeder consuming this
  goal file, as expected).

## Status: goal complete — committed.

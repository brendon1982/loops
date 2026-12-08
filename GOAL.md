# Goal 01: Board storage layer (SQLite Kanban catalogue + per-goal databases)

## Context

We are building a SQLite-backed Kanban board to replace the goals-folder
workflow. The master plan is in `investigations/kanban-scheduler-plan.md`
(read it first). This goal is Phase 1: the storage layer only.

## Hard constraints

- Do NOT modify `ralph_feeder.py`, the `goals/` folder contents (other than
  this file being consumed by the feeder), or anything in the `ralph/`
  package. Those are the frozen disaster-recovery path.
- All SQLite DDL must go through `ralphman/migrations.py` as append-only
  versioned migrations. Never hand-rolled DDL. Follow the conventions in
  `ralphman/chat_migrations.py` and the `migrations.py` module docstring.
- Dependency-free: Python stdlib only (sqlite3, json, etc.).
- Tests must never touch the real `data/` folder; use temp dirs.

## What to build

### 1. `ralphman/board_migrations.py`

Two new schemas registered with the migrations registry:

**Schema `"board"`** (database at `data/board.db`):
- Table `card_history` — append-only log of every card movement and state
  change:
  - `id` INTEGER PRIMARY KEY AUTOINCREMENT
  - `card_id` TEXT NOT NULL (indexed; not a FK constraint — cards can be
    deleted, history rows survive)
  - `from_column` TEXT (NULL for card creation)
  - `to_column` TEXT NOT NULL
  - `reason` TEXT NOT NULL — one of `create`, `user`, `scheduler`,
    `recovery`, `stop`
  - `exit_status` TEXT, `error` TEXT (populated when the move records a
    loop outcome)
  - `created` REAL NOT NULL
  - Rows are never updated or deleted; card deletion leaves history intact.
- Table `cards`:
  - `id` TEXT PRIMARY KEY
  - `title` TEXT NOT NULL
  - `description` TEXT NOT NULL DEFAULT ''
  - `column` TEXT NOT NULL — one of `backlog`, `todo`, `wip`, `done`, `failed`
  - `position` REAL NOT NULL — ordering within a column (midpoint inserts)
  - `workspace` TEXT — groundwork for multi-loop; nullable for now
  - `instance` TEXT — groundwork for multi-loop; nullable for now
  - `goal_db` TEXT — filesystem path to the card's per-goal database
  - `created` REAL NOT NULL, `updated` REAL NOT NULL
  - `started_at` REAL, `finished_at` REAL, `exit_status` TEXT, `error` TEXT

**Schema `"goal"`** (database at `data/goals/goal-<id>.db`, one per card):
- Table `goal`: single-row goal text (title, body, prompt columns or a
  key/value design — your call, document it).
- Table `iterations`: `number` INTEGER PRIMARY KEY, `status` TEXT,
  `started` REAL, `finished` REAL, plus step/token count columns.
- Table `events`: `seq` INTEGER PRIMARY KEY AUTOINCREMENT, `iteration`
  INTEGER, `kind` TEXT, `step` INTEGER, `payload` TEXT (JSON), `created` REAL.
- Table `exported`: high-water mark of events already flushed to the
  filesystem (single-row table with a `last_seq` column).

### 2. `ralphman/board.py`

Store module mirroring the structure and style of `ralphman/chats.py`:
- `BoardStore` class taking a path (default `data/board.db`).
- CRUD for cards; creating a card also creates its per-goal database and
  records the path in `goal_db`.
- `move_card(card_id, column, position=None, reason="user", exit_status=None,
  error=None)` — when position is None, append to the end of the target
  column; when given, insert at that position (midpoint between
  neighbours). Every successful move appends a `card_history` row
  (from_column, to_column, reason, exit_status, error). Card creation also
  records a history row (`from_column` NULL, reason `create`).
- `reorder(card_id, position)` — update position within the current column.
  Pure reordering within the same column does NOT write history (it is not
  a movement); note this decision in PROGRESS.md if you disagree.
- `card_history(card_id)` — full history for one card, oldest first.
- `board_history(limit, offset)` — board-wide history, newest first, for
  the board-wide feed.
- Listing cards grouped by column, ordered by position.
- Column validation: only the five allowed column names.

### 3. Tests

- `ralphman/tests/test_board_migrations.py` — step-up tests following the
  pattern in `ralphman/tests/test_migrations.py`: fresh DB runs all
  migrations; simulate an older version and step up.
- `ralphman/tests/test_board.py` — card CRUD, per-goal DB creation, move
  between columns, midpoint reordering, column validation, grouped
  listing; history rows written on create and every move with correct
  from/to/reason; history survives card deletion; `card_history()` and
  `board_history()` ordering and paging.

## Definition of done

- [ ] `python -m unittest ralphman.tests.test_board_migrations ralphman.tests.test_board -v` passes.
- [ ] The full existing test suites still pass (`node ralphman/tests/run-all.js`
      and the python unittest suites) — no regressions.
- [ ] No changes to `ralph/`, `ralph_feeder.py`, or other goal files.
- [ ] Update `PROGRESS.md` with what was done and any deviations from this file.

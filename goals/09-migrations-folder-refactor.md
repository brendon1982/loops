# Goal 08: Refactor — move migrations into their own folder

## Context

We are building a SQLite-backed Kanban board + in-server scheduler. The
master plan is in `investigations/kanban-scheduler-plan.md` (read it first).
Goals 01–08 are done. This goal is a pure cleanup refactor: the migration
modules currently sit in the root of `ralphman/` (`migrations.py`,
`chat_migrations.py`, `board_migrations.py`). Move them into their own
`ralphman/migrations/` package. No behaviour changes. This goal runs last
so the refactor covers every migration module, including the worktree
`branch` column migration from goal 08.

## Hard constraints

- Do NOT modify `ralph_feeder.py`, the `goals/` folder contents, or the
  `ralph/` package.
- Pure refactor: no schema changes, no behaviour changes, no new features.
  All existing tests must pass unchanged (modulo import paths in tests).
- Dependency-free: Python stdlib only.
- Migration rules still apply: migrations are append-only and forward-only;
  moving files must not alter any migration's version number or body.

## What to do

### 1. Create the `ralphman/migrations/` package

- `ralphman/migrations/__init__.py` — re-export the public API of the
  current `migrations.py` (the `migration` decorator, `Schema`,
  `register`, and whatever else tests import) so existing importers keep
  working with minimal churn.
- Move `migrations.py` → `ralphman/migrations/registry.py` (or a similar
  name of your choosing; document it).
- Move `chat_migrations.py` → `ralphman/migrations/chat_migrations.py`.
- Move `board_migrations.py` → `ralphman/migrations/board_migrations.py`.
- Keep the import fallbacks working: the modules currently support both
  `from ralphman import migrations` and `import migrations` (server runs
  with `ralphman/` itself on sys.path). Preserve both import styles or
  update all call sites consistently.

### 2. Update importers

- Find every importer (`server.py`, `chats.py`, `board.py`, tests, etc.)
  and update imports. Prefer keeping `from ralphman import migrations`
  working via the package `__init__.py` re-exports.
- Ensure the migration modules are still registered when the server
  starts (registration happens on import — make sure something imports
  the package the same way the old modules were imported).

### 3. Docs

- Update `ralphman/README.md`'s "Schema migrations" section to describe
  the new folder layout.

### 4. Tests

- All existing migration tests (`test_migrations.py`,
  `test_board_migrations.py` if present, chat migration tests) must pass
  with updated import paths.
- Add a small test asserting the package re-exports the public API, so a
  future refactor can't silently break the import surface.

## Definition of done

- [ ] No `migrations.py`, `chat_migrations.py`, or `board_migrations.py`
      left in the `ralphman/` root.
- [ ] Full Python test suites pass; `node ralphman/tests/run-all.js`
      passes (no regressions).
- [ ] Server starts cleanly (manual smoke test with `--data-dir` temp dir)
      and existing databases (chats, board) open without re-migration.
- [ ] `ralph/`, `ralph_feeder.py`, and other goal files untouched.
- [ ] Update `PROGRESS.md`.

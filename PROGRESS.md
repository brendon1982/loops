# Progress

## Goal 08 — migrations folder refactor

### Current state (iteration 6) — COMPLETE

The refactor is complete and fully verified.

- `ralphman/migrations/` package exists: `__init__.py` (re-exports the
  public API of `registry`, imports both schema modules so all schemas
  register on package import, and aliases the package + schema modules
  under the bare names `migrations` / `chat_migrations` /
  `board_migrations` in `sys.modules`), `registry.py` (was
  `migrations.py`), `chat_migrations.py`, `board_migrations.py`.
- Old files removed from `ralphman/` root (git shows renames).
- Migration bodies and version numbers untouched (pure move).

### Import fixes made this iteration

- `migrations/chat_migrations.py` and `migrations/board_migrations.py`
  now import the core mechanism via `from . import registry as
  migrations` (bare `import registry as migrations` fallback), instead
  of the old `from ralphman import migrations` / `import migrations`.
- `chats.py`, `board.py`, `log_exporter.py` now use
  `from ralphman.migrations import chat_migrations / board_migrations /
  registry as _migrations` in the package-style branch, keeping the bare
  fallback for the `cd ralphman` server invocation.
- Tests `test_board.py`, `test_chats.py`, `test_scheduler.py`,
  `test_log_exporter.py` add `ralphman/migrations/` to `sys.path` so the
  bare `import board_migrations` / `import chat_migrations` lines resolve
  to the package's modules (aliased in `sys.modules` by
  `migrations/__init__.py`).

### Smoke-test failure resolved

The iteration-5 smoke failure (`python ralphman/server.py --data-dir
<tmp>` from the workspace root) was a genuine regression: HEAD starts
fine from the workspace root (verified via a temporary git worktree at
HEAD), but the refactor broke the bare-import fallback because
`chat_migrations`/`board_migrations` no longer sit in `ralphman/` root.
Fixed by the import changes above.

### Verified

- Full Python suite: `python -m unittest discover -s ralphman/tests -p
  "test_*.py"` — 316 tests, OK (run twice, before and after the import
  fixes).
- `node ralphman/tests/run-all.js` — 11/11 test files passed, 18 JS
  assertions passed.
- Server smoke test from workspace root: `python ralphman/server.py
  --data-dir <tmp>` starts cleanly ("RalphMan serving on
  http://127.0.0.1:8000"); restart against the same data dir also starts
  cleanly; `chats.db` user_version=1, `board.db` user_version=3 — no
  re-migration.
- Server smoke test the supported way (`cd ralphman && python server.py
  --data-dir <tmp>`) also starts cleanly.
- `ralph/`, `ralph_feeder.py`, `goals/` untouched by this work (the
  `GOAL.md` / `goals/09-...` changes were made by the goal feeder).
- `ralphman/README.md` "Schema migrations" section describes the new
  `migrations/` package layout.
- `PackageSurfaceTests` in `test_migrations.py` guards the package's
  public import surface.
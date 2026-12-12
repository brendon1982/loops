# Goal: Split ralphman/board_api.py into route groups

`ralphman/board_api.py` is 1,344 lines and has grown 143% since the last
audit. Split it into route-group modules so no single file exceeds ~500
lines.

## Steps

1. Read `ralphman/board_api.py` fully and inventory its routes/endpoints,
   grouping them by domain (e.g. board cards, features, goals, pipeline,
   tags/links/comments, misc).
2. Check how the app registers routes (Flask blueprint? FastAPI router?
   plain functions?) with `search_file` for how `board_api` is imported.
3. Split into a `ralphman/board_api/` package (or sibling modules) with one
   module per route group, keeping the public registration entry point
   working unchanged.
4. Update imports across the repo.
5. Run `ralphman/tests/test_board_api.py` and any other tests touching the
   API; all must pass.
6. Verify no new module exceeds 500 lines.
7. Update `PROGRESS.md`, commit, and output `<promise>COMPLETE</promise>`.

## Constraints

- Pure refactor: identical HTTP behavior, identical route paths and
  payloads.
- All existing tests must pass unchanged.
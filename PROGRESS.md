# Progress

## Iteration 3 (Goal C: progress in SQLite) — final verification

Accomplished:
- Fixed the flaky concurrency test. Root cause: `sqlite_conn.connect`
  runs `PRAGMA journal_mode=WAL` inside the factory, and that pragma can
  fail with "database is locked" while another writer holds the write
  lock. The connect call sat *outside* `_mutate`'s try block, so the
  error escaped the retry loop. Fix: open the connection inside the
  try (with `conn = None` guards in the rollback/close paths) so a
  locked connect is retried like a locked statement.
- Verified: `ralph2.tests.test_progress_store` passes 10/10 repeated
  runs (was ~50% flaky before).
- Full suites all pass: ralph2 (47), tools (339), tests/ (27),
  ralphman (417).
- Fixed `ralphman/tests/test_board.py::test_goal_database_is_migrated`:
  the goal DB now has a fifth table (`progress`, migration 5); the
  expected table list was updated.
- v1 untouched: `git status ralph/` is clean.

Current state: all acceptance criteria met and verified. Workspace has
uncommitted changes ready for the final commit.

Next step: commit all changes with a descriptive message.

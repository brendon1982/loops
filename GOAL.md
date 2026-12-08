# Goal: SQLite migrations core — version tracking and transactional apply

Build the foundation of a stdlib-only SQLite migrations utility for
RalphMan. This goal delivers the core mechanism only: version tracking,
ordered migration application, and the correctness guarantees. Schema
helpers and converting the existing schemas come in later goals
(002, 003).

## Problem

Schema changes are currently handled by `CREATE TABLE IF NOT EXISTS`
statements in `ralphman/chats.py` (`_init_catalogue()` and
`_init_chat_db()`). There is no migration mechanism:

- `IF NOT EXISTS` is a no-op on existing databases, so any schema change
  silently leaves existing databases stale and fails at query time with
  `no such column` — not at startup.
- There is no version tracking (`PRAGMA user_version` is never read or
  written), so there is nothing to compare against.
- More schemas and collections of SQLite databases are coming, and their
  schemas will change. Without a migration path, every change breaks
  existing data directories.

## Fix

Create a new module `ralphman/migrations.py` (stdlib only, no packages)
containing three concepts:

1. **`Migration`** — a version number (int), a short human-readable
   description, and a callable receiving an open `sqlite3.Connection`.
   Provide a decorator or factory so migration sets read as an ordered
   list. Versions must be strictly increasing within a set.

2. **`Schema`** — a named collection of migrations (e.g. `"chats"`,
   `"chat-messages"`), with:
   - `current_version(conn) -> int` — reads `PRAGMA user_version`.
   - `migrate(conn) -> None` — applies every migration with a version
     greater than the current one, in order, up to the latest.

3. **A registry** — maps schema names to `Schema` objects, so each store
   (`ChatStore` today, future stores tomorrow) can declare which schema
   it owns without the utility knowing anything about chats.

### Correctness properties (design for these explicitly)

- **Atomicity per migration**: each migration and its `user_version`
  bump run in a single transaction. SQLite DDL is transactional, so a
  failure mid-migration leaves the database exactly at the previous
  version. On failure, raise an error that names the failing migration
  and states the database is intact.
- **`BEGIN IMMEDIATE`**: the server and feeder are separate processes
  that can open the same databases. Acquire the write lock at
  transaction start (with a connect timeout) so two processes racing to
  migrate produce one winner and one waiter, not a lock deadlock.
- **Ahead-of-code detection**: if a database's `user_version` is higher
  than the latest known migration, fail loudly with a clear message.
  Do not attempt any cleverness; the codebase does not support
  rollbacks and the tool must say so.
- **Idempotent `migrate()`**: calling it on an already-current database
  is always a no-op.
- **Fresh databases run all migrations from 0** — there is no separate
  "current schema snapshot". This guarantees the fresh-build path and
  the upgrade path converge.
- **Linear, forward-only, append-only**: no down migrations, no
  branching, no graph. A bad migration is fixed by a new migration.

### Explicitly out of scope for this goal

- Schema-change helper functions (goal 002).
- Converting the existing `CREATE TABLE` statements to migrations
  (goal 003).
- CLI tooling beyond what the tests need.

## Acceptance criteria

- `ralphman/migrations.py` exists with `Migration`, `Schema`, and a
  registry; stdlib only.
- `Schema.migrate()` satisfies every correctness property above.
- A new test module `ralphman/tests/test_migrations.py` covers:
  - empty database migrates to latest;
  - step-up from each version N to N+1;
  - migrate twice is a no-op;
  - ahead-of-code version raises a clear error;
  - a migration that raises leaves `user_version` and schema unchanged
    (atomicity);
  - fresh-build equals step-up (compare `sqlite_master` dumps).
- No existing behaviour changes in this goal — `chats.py` is untouched.
- The full Python test suite passes (`ralphman/tests` and
  `test_ralph_feeder.py`).
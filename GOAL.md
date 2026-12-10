# Goal 21: Root out raw `sqlite3.connect` calls in tests behind a shared test helper

## Background

Production DB connections are already disciplined: every runtime call
site goes through `tools/sqlite_conn.py` (writer/reader/readonly,
WAL, busy timeout, row factory), with the single documented exclusion
of `ralphman/migrations/registry.py::connect()` for migration
connections (autocommit, own timeout semantics).

Tests are not. A sweep found ~48 raw `sqlite3.connect()` calls
scattered directly in test files, bypassing both the production
factories and the two shared template harnesses
(`ralphman/tests/db_template.py`, `tools/db_template.py`):

| File | Raw connects |
|---|---|
| `ralphman/tests/test_board.py` | 20 |
| `ralphman/tests/test_chats.py` | 9 |
| `tools/test_board_insight.py` | 5 |
| `tools/test_board_query.py` | 3 |
| `ralphman/tests/test_scheduler_service.py` | 2 |
| `ralphman/tests/test_server.py` | 2 |
| `ralphman/tests/test_agent_sinks.py`, `test_board_api.py`, `test_board_migrations.py`, `test_board_sse.py`, `test_db_template.py`, `test_migrations.py`, `test_pipeline_api.py`, `tools/test_board_search.py` | 1 each |

Most of these are direct inspection/assertion queries against
throwaway test databases (checking rows, schema, goal DBs). They work,
but each one re-decides journal mode, timeout, and row factory ad hoc,
and they drift from the discipline the harnesses and factories
establish.

## What to do

### 1. Add a small test-only connection helper

Create **`tools/test_db.py`** — the appropriate home for it: it sits
next to `tools/sqlite_conn.py` (the production factory it mirrors) and
next to `tools/db_template.py` (the existing board-tool test harness),
and it is importable from both test trees (`ralphman/tests/` and
`tools/`) with just the repo root on `sys.path`, matching the import
discipline of `tools/db_template.py`.

The helper should be deliberately tiny — a thin, opinionated wrapper,
not a framework. Suggested surface (adjust names/shape as fits the
repo's style, but keep it minimal):

- `inspect_connect(path, *, row_factory=True, timeout=...)` — open a
  throwaway test database for inspection/assertion queries. Defaults
  chosen for test ergonomics: `journal_mode="OFF"` (throwaway DBs skip
  the WAL close-time checkpoint — the established test seam),
  `sqlite3.Row` row factory, short busy timeout.
- A context-manager variant (mirroring `sqlite_conn.connection`) for
  the many call sites that want commit/rollback/close discipline.
- Module docstring stating the rule: **tests open throwaway databases
  only through this helper or the template harnesses; raw
  `sqlite3.connect` in test files is not allowed** (enforced by the
  sweep in step 3). Production code never imports this module.

Do NOT route the helper through `tools/sqlite_conn.connect` in a way
that changes production behaviour; it may call it with the test seam
(`journal_mode="OFF"`) or use `sqlite3.connect` directly — whichever
keeps the production factory untouched and the helper honest about
being test-only.

### 2. Migrate every raw call site

Replace all ~48 raw `sqlite3.connect()` calls listed above with the
helper. Rules:

- Preserve each test's semantics exactly: same queries, same
  assertions, same expected rows. This is a plumbing change, not a
  behaviour change.
- Where a test intentionally exercises a specific journal mode or
  concurrency behaviour (e.g. tests that must keep WAL — the
  `db_template.py` docstring notes modules exercising concurrent
  access must keep `journal_mode=None`), pass the appropriate keyword
  explicitly rather than forcing the default.
- Where a call site is genuinely testing the connection factory
  itself (e.g. `tools/test_sqlite_conn.py`), leave it alone — testing
  the factory with the factory would be circular.

### 3. Add a guard so it stays rooted out

Add a lightweight test (in `tools/` or `ralphman/tests/`, following
the repo's existing test conventions) that scans the test tree for
raw `sqlite3.connect(` occurrences and fails if any are found, with
an explicit allowlist for:

- `tools/test_sqlite_conn.py` (factory self-tests)
- `tools/test_db.py` itself (the helper's implementation)
- any other call site justified in a comment in the allowlist

Keep the scan simple (text scan over `*.py` under the test trees,
excluding `__pycache__`); no AST parsing needed.

## Explicitly out of scope

- No changes to `tools/sqlite_conn.py` or `ralphman/migrations/registry.py`
  (Goal 20 owns the best-effort pragma hardening there).
- No changes to the production call sites — they are already routed
  through the two production touch points.
- No restructuring of the template harnesses (`db_template.py`); they
  stay as they are. The helper complements them for inspection
  queries.
- No changes to `run_tests_parallel.py` sharding.

## Verification

1. `python run_tests.py` — full suite green (53 Python modules + JS).
2. `python run_tests_parallel.py` — full parallel run green.
3. The new guard test passes, and deliberately adding a raw
   `sqlite3.connect` to a scratch test file makes it fail (sanity
   check, then remove the scratch file).
4. `grep -rn "sqlite3.connect" --include="*.py"` over the test trees
   shows only the allowlisted files.

## Notes

- Keep the helper small and boring; its value is that there is exactly
  one place in tests that decides how a throwaway DB is opened.
- Follow the repo's existing docstring/comment style (see
  `tools/sqlite_conn.py` and `tools/db_template.py` for the model).
- If during migration a call site turns out to need something the
  helper doesn't offer, extend the helper rather than special-casing
  the test.
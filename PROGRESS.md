# Goal 15 — Progress record: round-scoped rows — COMPLETE

## What was done

- **Migration 7** (`ralphman/migrations/goal_migrations.py`): rebuilds
  `progress` as `(id, round, text, updated)` with `PRIMARY KEY (id,
  round)`. `ALTER TABLE ADD COLUMN` alone was insufficient — `id` was
  `INTEGER PRIMARY KEY` (rowid alias), so a second round row with
  `id = 1` violated uniqueness. The rebuild copies existing rows with
  `round = 1` (lossless; no blob splitting).
- **`ProgressStore`** (`ralphman/loop/progress_store.py`): every API
  method takes an optional `round`. `round=None` reads return the
  concatenated view under `## Round N` headers (a lone bare round-1
  row renders byte-identically — the compatibility contract);
  `round=N` reads return that row's stored text verbatim. Writes with
  `round=None` land in round 1; `_mutate` is round-scoped inside one
  `BEGIN IMMEDIATE` with the existing busy-timeout retry loop.
- **Loop side: zero changes** — `loop_runner.py` untouched; the loop's
  record lives in round 1.
- **Tests**: new `TestRounds` class in
  `ralphman/loop/tests/test_progress_store.py` (8 round-scoped tests);
  migration step-up test in `test_board_migrations_goal_upgrade.py`;
  version bumps in `test_board_migrations_goal_registration.py`.
  Comment guardrail: goal numbers removed from comments/docstrings.

## Verification

- `bash run_tests.sh`: PASS — 161 modules, 2038 tests, 0 failures.
- `test_coordinator_progress_record.py::test_record_persists_across_two_rounds`
  passes unchanged.
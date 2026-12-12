# Progress

## Goal: Split ralphman/migrations/board_migrations.py (524 lines)

### Done this iteration

- Split the DDL of `ralphman/migrations/board_migrations.py` into three
  sibling modules (all well under 500 lines):
  - `board_core_migrations.py` (249 lines) — board migrations 1–8
    (cards, card_history, card_search, tags/card_tags, card_links,
    card_comments, loop_config).
  - `board_schema_migrations.py` (~320 lines) — board migrations 9–13
    (features, cards.feature_id, pipeline tables, event queue,
    watch_subscriptions) plus the `BOARD_SCHEMA` definition and its
    `register()` call. It imports the 1–8 migration functions from
    `board_core_migrations` for the schema list.
  - `goal_migrations.py` (195 lines) — the "goal" schema (goal,
    iterations, events, exported, progress) plus `GOAL_SCHEMA` and its
    `register()` call.
- Rewrote `board_migrations.py` as a thin compatibility facade
  (~70 lines) re-exporting `migrations`, `BOARD_SCHEMA`, and
  `GOAL_SCHEMA`, so all existing importers (`ralphman/board/db.py`,
  `ralphman/agent/sinks.py`, `ralphman/log_exporter.py`,
  `ralphman/loop/*`, tests) keep working unchanged.
- Updated `ralphman/migrations/__init__.py`: imports the three new
  modules (registration at import time) and documents the new layout.
- Verified migration function bodies are byte-identical to the original
  (diffed all 18 functions against the pre-split file).
- Tests passing: `test_board_migrations_goal_registration`,
  `test_board_migrations_upgrade`, `test_board_migrations_upgrade_late`,
  `test_board_migrations_goal_upgrade` (20 tests OK) and
  `test_migrations_package_surface` (3 tests OK).

### Done (final iteration)

- Ran the full suite (`python run_tests_parallel.py`): 1556 tests, all
  pass except `tools/test_tools_helpers`, which fails identically on the
  pre-split tree (verified via `git stash`) — it is a helper module with
  zero test cases ("NO TESTS RAN"), a pre-existing harness quirk
  unrelated to this goal.
- Removed `"ralphman/migrations/board_migrations.py"` from `ALLOWLIST`
  in `tests/test_file_size_guardrail.py`; the guardrail tests now pass.
- Committed and completed.

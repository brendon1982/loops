# Progress — Goal 28: watch subscriptions table and register-and-return contract

## Status: COMPLETE — full suite green, committed

All code and tests for Goal 28 are written. Targeted suites pass:
- `ralphman.tests.test_board_migrations` — 20 tests OK
- `tools.test_goal_watch` — 24 tests OK (rewritten for the new contract)
- `tools.test_goal_tools`, `tools.test_intent`, `tools.test_tools` — 140 tests OK
- `ralphman.tests.test_events_log` — 12 tests OK (after version-assertion fix)

The last full `python run_tests.py` run (before the test_events_log fix)
showed 12/12 files passing except `ralphman/tests/test_events_log`,
which has since been fixed and verified in isolation.

Final verification this iteration: `python run_tests.py` — **12/12 test
files passed**. Changes committed.

## What was done this iteration

### 1. Migration 13 (`ralphman/migrations/board_migrations.py`)
- New `_create_watch_subscriptions_table` (version 13), appended to
  `BOARD_SCHEMA`: `id` (autoincrement PK), `chat_id TEXT NOT NULL`,
  `target_kind` (CHECK goal/feature), `target_id TEXT NOT NULL`,
  `condition TEXT NOT NULL`, `status` (CHECK pending/fired/expired,
  default `pending`), `created REAL NOT NULL`, `fired_at REAL`.
- Indexes: `idx_watch_subscriptions_target (target_kind, target_id)`
  and `idx_watch_subscriptions_chat_id (chat_id)`.
- Module docstring updated (table list + design note on lazy expiry).

### 2. Shared contract (`tools/watch_support.py`, new)
- `register_subscription(store, chat_id, target_kind, target_id,
  condition) -> (sub_id, error)` — validates, existence-checks the
  target, inserts one pending row. Store-agnostic (uses `_board()`,
  `get_card`/`get_feature`, `board_path`).
- Condition vocabularies: goal `done/failed/any` (default `any`),
  feature `complete/attention/left_running` (default `left_running`);
  `DEFAULT_CONDITIONS` dict (first vocabulary entry is NOT the default
  — this was a bug caught by tests and fixed).
- `expire_pending_for(store, kind, id)` — lazy fire-time expiry: marks
  a deleted target's pending rows `expired`; returns rowcount.
- `target_exists`, `validate_condition`, `format_registration`
  ("subscription #N created; you will be notified when the ...
  condition is met ...").
- Decision recorded: **lazy expiry at fire time** (no deletion hooks),
  per GOAL.md's recommendation.

### 3. `tools/goal_watch.py` rewritten
- Register-and-return only: `goal_watch(store, goal_id, until=None,
  chat_id=None)`. Dropped `timeout_s`, `cancel_check`, `sleep`,
  `monotonic`, `POLL_INTERVAL_S`, `DEFAULT/MAX_TIMEOUT_S`, the whole
  polling loop, and `_fmt_watch_result`. Spec description updated
  (contains "goal", no "database"/"sqlite" — SpecTextTests pass).
- `TERMINAL_COLUMNS` / `ACTIVE_COLUMN` constants kept.

### 4. `tools/core.py` goal_watch branch
- Forwards `chat_id` (already an `execute_tool` parameter); no longer
  forwards `timeout_s` / `cancel_check`. Comment updated.

### 5. Tests
- `ralphman/tests/test_board_migrations.py`: version assertions bumped
  12→13 (10 places); fresh test asserts `watch_subscriptions` table,
  columns, and both indexes; new `test_step_up_from_version_12`
  (slices `[:12]`, checks CHECK constraints reject bad kind/status).
- `ralphman/tests/test_events_log.py`: `test_existing_database_migrates_cleanly`
  now asserts `schema.latest_version` instead of hard-coded 12.
- `tools/test_goal_watch.py` fully rewritten (24 tests): registration
  returns id immediately; pending row correct (via
  `tools/test_db.inspect_connect`); no-polling source assertions
  (no sleep/monotonic/POLL_INTERVAL/timeout_s/cancel_check in the
  module, no timeout_s in the spec); duplicate registrations allowed;
  durability across store instances; validation errors (missing
  goal_id/chat_id, unknown goal, invalid condition); lazy expiry
  (delete goal → `expire_pending_for` marks expired, idempotent);
  shared-contract feature-kind tests (goal 31 reusability); dispatch
  through chat registry with `chat_id`, missing-chat_id error, broken
  store, loop-registry blindness. `setUp` clears `watch_subscriptions`
  (template DB is shared per class).

## Notes for next iteration
- Run `python run_tests.py`; if green, `git add -A && git commit` with
  a concise message (GOAL.md/PROGRESS.md changes and the staged
  deletion of the old goal file are included).
- The remaining `current_version(conn), 12` at
  `ralphman/tests/test_board_migrations.py:523` is intentional — it is
  inside `test_step_up_from_version_12` asserting the *pre*-step-up
  version.

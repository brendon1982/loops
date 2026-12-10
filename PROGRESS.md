# Progress

## Goal 10: Features schema and store — IMPLEMENTED, full suite passing

### What was built (this iteration)

1. **Migrations** (`ralphman/migrations/board_migrations.py`), board schema
   bumped 8 → 10:
   - Migration 9: `features` table (`id, title, description, status
     CHECK(draft|running|reviewing|complete|attention), position REAL,
     needs_attention INTEGER DEFAULT 0, worktree_path TEXT nullable,
     created, updated`).
   - Migration 10: `cards.feature_id TEXT` via `migrations.add_column`
     (nullable; existing cards unaffected) + `idx_cards_feature_id`.
     Deliberately NOT a SQLite FK (store enforces in code, matching the
     schema's no-FK-on-catalogue-ids convention).

2. **BoardStore feature methods** (`ralphman/board.py`):
   - `create_feature` (uuid4 hex id, `_next_feature_position` midpoint
     scheme, history row reason `create`, FTS index row),
     `get_feature`, `update_feature` (status change appends history
     reason `status`; text edit refreshes FTS), `delete_feature`,
     `list_features` (position order), `features_by_status`,
     `set_card_feature`, `cards_for_feature`, `feature_rollup`
     (per-column counts + `total` + `needs_attention`),
     `feature_history`. New `FeatureNotFoundError`; `FEATURE_STATUSES`,
     `FEATURE_REASONS` constants; `_CARD_FIELDS` gained `feature_id`;
     `create_card` accepts optional `feature_id` (existence-checked).
   - **Deletion policy (decision 14)**: cascade for non-done child cards
     (goal DBs removed via `delete_card`); done cards kept with their
     `feature_id` cleared; feature's FTS rows removed; feature history
     rows survive (card_history is append-only).
   - **Stop-then-delete mechanism (documented)**: `BoardStore` takes an
     optional `stop_hook` callable. `delete_feature` (and `delete_card`
     for a wip card) calls it before removing a running card's rows.
     `paths.get_board_store()` wires it to `scheduler_service.
     _stop_current_loop()` → `Scheduler.stop_current()` (sets the
     per-run cancel event so the loop observes cancellation).
     `paths.configure()` clears the hook on the old store.

3. **History**: feature status changes reuse `card_history` with the
   feature id as `card_id` (`from_column`/`to_column` hold the status,
   reason `create`/`status`) — the recommended option; documented in
   module docstrings.

4. **Search index**: feature title+description indexed into `card_search`
   with source `feature` (feature id in `card_id`); hooks
   `_index_feature`/`_unindex_feature`/`refresh_feature_search`;
   included in `rebuild_search_index` and the bootstrap rebuild.
   `tools/board_search.py` updated: LEFT JOIN so feature rows survive
   without a cards row; column filter exempts features; feature titles
   resolved via `get_feature`. Output line format unchanged
   ("N card(s)") so existing tool tests pass.

5. **Tests**: `test_board_migrations.py` — version assertions bumped to
   10, fresh-DB table/column/index checks, new `test_step_up_from_version_8`
   (features table, feature_id column+index, existing data untouched,
   status CHECK enforced). `test_board.py` — new `FeatureStoreTest`
   (~35 tests): CRUD, ordering, status transitions/history, scoping,
   rollup, deletion policy (cascade non-done, keep done, stop-hook fires
   for wip only), FTS (create/update/delete/rebuild/bootstrap/match).

### Verification (actually run)

- `python -m unittest ralphman.tests.test_board ralphman.tests.test_board_migrations` — 157 tests OK.
- `python run_tests.py` — full suite PASS (tests, feeder, tools, ralphman, loop, js).
- Manual smoke: feature found by `board_search` MATCH; stop_hook wiring
  via `paths.configure` + `get_board_store` verified.

### Notes / caveats

- `goal_proposals` table does not exist yet (later goal in the series);
  the "plus their goal proposals" part of the deletion policy is a
  no-op until that table lands — revisit in the proposals goal.
- `worktree_path` is written by nothing yet (reserved, per decision 5).
- No API/UI/scheduler behaviour changes beyond the stop_hook wiring.

### Next step

Goal 10 acceptance criteria are all met and the full suite passes:
commit the work with a descriptive message, then move to the next goal
in the feature-level series (pipeline runs / proposals schema, per
`investigations/feature-level-work-and-review-pipeline.md`).
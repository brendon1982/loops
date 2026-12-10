# Goal 10: Features schema and store

Add the feature entity to the board: a `features` table in board.db,
a `feature_id` FK on cards, store CRUD + rollup queries, and FTS
indexing of feature text. No API, no UI, no scheduler changes — this
goal is storage only.

Depends on: nothing (first goal of the feature-level work series;
see `investigations/feature-level-work-and-review-pipeline.md` for
the full design and settled decisions).

## Context — the existing patterns to copy

- `ralphman/migrations/board_migrations.py`: append-only,
  forward-only migrations registered per schema (`BOARD_SCHEMA`,
  `GOAL_SCHEMA`). New board migrations are new `@migrations.migration(N, ...)`
  functions appended to the board schema list. Step-up tests live in
  `ralphman/tests/test_board_migrations.py`.
- `ralphman/board.py` (`BoardStore`): card CRUD, tags, links,
  comments, history, search index. Feature methods mirror these.
- Search index: `card_search` FTS5 with a manual sync pattern
  (`_index_card` / `_unindex_card` / `refresh_card_search`); FTS
  cannot reach across databases, so feature text (which lives IN
  board.db) can be indexed with the same manual pattern — and unlike
  goal text, no cross-database read is needed.

## What to build

1. **Migration (board schema)**:
   - `features` table: `id TEXT PRIMARY KEY, title TEXT NOT NULL,
     description TEXT NOT NULL DEFAULT '', status TEXT NOT NULL
     DEFAULT 'draft'` (one of `draft|running|reviewing|complete|
     attention`), `position REAL NOT NULL, needs_attention INTEGER
     NOT NULL DEFAULT 0, worktree_path TEXT` (nullable, future
     worktree-per-feature use), `created REAL NOT NULL, updated REAL
     NOT NULL`.
   - `cards.feature_id TEXT` column (nullable; existing cards
     unaffected). SQLite `ALTER TABLE ADD COLUMN` in a migration.
   - Index on `cards.feature_id`.

2. **BoardStore feature methods** (mirror the card method style):
   - `create_feature(title, description="", status="draft",
     position=None)` — id generation matching card ids, position via
     the existing `_next_position` midpoint scheme, history row
     (reason `create`).
   - `get_feature(feature_id)`, `update_feature(feature_id, title=,
     description=, status=, needs_attention=)` (updated timestamp),
     `delete_feature(feature_id)` — **settled policy: cascade for
     non-done child cards.** Deleting a feature deletes its goal
     cards that are not in `done` (and their goal DBs), plus their
     goal proposals. Done cards are kept (their history/events
     survive; `card_history` is append-only and survives card
     deletion by design). Cleanup: if a deleted feature's card is
     currently running (wip), the deletion path must stop/cancel
     that loop first (coordinate with the scheduler's cancel event /
     stop mechanism) before removing rows — document the mechanism
     in PROGRESS.md.
   - `list_features()`, `features_by_status()`.
   - `set_card_feature(card_id, feature_id)` / feature scoping on
     card reads: `get_card` includes `feature_id`; a
     `cards_for_feature(feature_id)` query.
   - Rollup query helper: `feature_rollup(feature_id)` returning
     counts of the feature's cards per column (used later by the
     coordinator; test it now).

3. **History**: feature status changes recorded in `card_history`
   (the table is card-keyed; either add feature rows with the feature
   id as `card_id` — document this — or a parallel `feature_history`
   table; recommendation: reuse `card_history`, it is append-only and
   already survives deletion).

4. **Search index**: index feature title + description into
   `card_search` with source `feature` (same manual-sync pattern as
   cards; refresh on create/update/delete; include in
   `rebuild_search_index`). `board_search` then finds features with
   no tool changes.

5. **Tests** (`ralphman/tests/test_board.py`,
   `test_board_migrations.py`):
   - Migration step-up: fresh DB has the new table/column; old DB
     migrates; existing data untouched.
   - CRUD, ordering, status transitions, rollup counts, deletion
     policy (cascade non-done, keep done, stop-then-delete for a
     running feature).
   - FTS: features are found by `board_search`; updates re-index.

## Acceptance criteria

- [ ] board.db migration adds `features` and `cards.feature_id`
      append-only; step-up tests pass.
- [ ] BoardStore supports feature CRUD, status changes, rollup
      queries, and card scoping by feature.
- [ ] Feature text is searchable via the existing search index.
- [ ] The full Python test suite passes.

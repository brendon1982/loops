# Progress — Goal 26: board_search indexing (comments, pipeline data)

## Done this iteration

### Implementation (ralphman/board.py)
- `_index_comments(conn, card_id)`: new static helper — joins all of a
  card's `card_comments` texts into one `comment` source row.
- `_index_card` docstring updated (comments indexed separately).
- `add_comment`: deletes any stale `comment` row and re-inserts the
  joined comment row in the same transaction (keeps index in sync).
- `refresh_card_search`: now also calls `_index_comments`.
- `rebuild_search_index`: now also indexes comments per card.
- `_index_pipeline(conn, feature)`: new static helper — one `pipeline`
  source row per feature joining `pipeline_steps.error` texts (via
  `pipeline_runs.feature_id`) plus `goal_proposals` title/body. Full
  `pipeline_events` transcripts deliberately NOT indexed (documented
  cut in the module docstring: high-volume machine noise).
- `refresh_feature_search`: now also calls `_index_pipeline`.
- `_unindex_feature`: deletes both `feature` and `pipeline` source rows
  (so `delete_feature` removes pipeline index rows too).

### Tool (tools/board_search.py)
- SQL now treats `pipeline` like `feature` as a feature-side source
  (standalone rows, exempt from the column filter).
- `is_feature` detection covers both `feature` and `pipeline` sources;
  `_title_of` falls back to the card lookup when the feature row is gone.
- Module docstring and TOOL_SPEC description updated to mention the
  new sources (card, goal, comment, feature, pipeline).

### Tests
- ralphman/tests/test_board.py: 13 new tests (comment indexing on
  add/refresh/rebuild/delete/FTS-match; pipeline indexing on
  refresh/rebuild/delete/FTS-match, stale-row replacement, no-row when
  pipeline has no errors/proposals). All pass.
- tools/test_board_search.py: 5 new tests (comment match, combined
  source listing, pipeline error match, proposal title match, column
  filter exemption). **Not yet run** — added at the very end.

## Verified
- `python -m unittest ralphman.tests.test_board tools.test_board_search`
  → 185 tests OK (before the 5 new tool tests were added).

## Final verification (this iteration)
- `python -m unittest tools.test_board_search` → 33 tests OK.
- `python run_tests.py` → 11/11 test files passed. One pre-existing
  failure in `ralphman/tests/test_chat_engine.py` (tool registry count
  assertion still said 24 after goal 25 added `feature_pipeline` and
  `pipeline_events`); confirmed pre-existing via `git stash`, then fixed
  the stale assertion to 26. Suite now fully green.
- Committed.

## Notes / gotchas
- `add_comment` must DELETE the old `comment` row before re-inserting
  (a second comment would otherwise duplicate the joined row) — this
  was a real bug caught by tests mid-iteration.
- Pipeline rows are keyed by feature id in `card_search.card_id`;
  pipeline tables are not cascade-deleted with the feature, so
  `_unindex_feature` explicitly removes `pipeline` rows.
- Pipeline writes (finish_pipeline_step, record_proposal) do NOT
  refresh the index directly; the next feature edit or full rebuild
  picks them up (documented in the module docstring).
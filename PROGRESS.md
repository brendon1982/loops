# Progress

## Goal: split ralphman/board.py into a board package — DONE

- `ralphman/board.py` (1,535 lines, single `BoardStore` class) replaced by
  the `ralphman/board/` package. `BoardStore` is composed from mixins, one
  module per responsibility group:
  - `_common.py` (109) — constants, field tuples, `goal_db_path`,
    `_normalise_tag_names`, `_read_goal_row`, `CardNotFoundError`,
    `FeatureNotFoundError`
  - `db.py` (179) — `_board` connection factory, migrations, position
    scheme, history append helpers, `_remove_file`
  - `cards.py` (267) — card CRUD, move/reorder, listing, loop-config seed
  - `features.py` (413) — feature CRUD, scoping, rollup, pipeline storage
  - `tags.py` (88), `links.py` (176), `comments.py` (50),
    `history.py` (33), `search.py` (230) — FTS5 index maintenance
  - `__init__.py` (175) — package docstring, re-exports, `BoardStore`
    (mixin composition + `__init__` only)
- No module exceeds 500 lines (largest: features.py at 413; target ~400
  met except features.py, which is a single cohesive group).
- `ralphman/board.py` is now a thin compatibility shim: in server mode
  (`ralphman/` on sys.path, `import board`) it loads the sibling package
  and replaces `sys.modules["board"]` with it, so the existing
  plain-name/qualified dual-import dance in `paths.py`, `board_api.py`,
  `coordinator.py`, and `scheduler.py` keeps resolving to one module
  object (exception classes stay identical). No consumer files needed
  changes.
- Verification: `python run_tests.py --python-only` — 70 modules,
  1,524 tests, 0 failures (run twice, including after removing the stale
  `board.cpython-315.pyc`). Board-specific suites
  (test_board, test_board_api, test_board_migrations, test_board_sse,
  test_features_api, test_module_split, test_db_template) all pass.
- Note: pre-existing uncommitted changes in `tools/*.py`, `GOAL.md`, and
  `PROGRESS.md` predate this goal and were left untouched.

## Re-verification (this iteration)

- `python run_tests.py ralphman` — 36 modules, 866 tests, 0 failures
  (VERDICT: PASS). One earlier run showed a single failure in
  `test_chat_endpoints`, but that module passes in isolation and the full
  suite passed on rerun — a flaky/order-dependent test unrelated to the
  board refactor (chat endpoints do not touch `ralphman/board/`).

## Next step

None — the goal is fully achieved and verified; the refactor is committed
(c1fd7c4). If the loop continues, the only optional follow-up would be
splitting `features.py` (413 lines) further, which is not required by the
goal's constraints.
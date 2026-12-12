# Progress

## Goal: Split ralphman/tests/test_board.py by feature — DONE

The `ralphman/board/` package split (goal 01) had already landed, so the
tests were split by the same responsibility groups.

### What was done

- Inventoried `ralphman/tests/test_board.py` (1,514 lines, 157 tests in
  5 classes: `BoardStoreTest`, `LoopConfigSeedTest`, `BlockedCardsTest`,
  `FeatureStoreTest`, `JournalModeSeamTest`).
- The repo's convention is flat `test_*.py` modules in `ralphman/tests/`
  (discovered by `run_tests_parallel.py` via `os.listdir`), so the tests
  were split into sibling modules rather than a subdirectory. Shared
  fixtures already live in `db_template.py` (`BoardTemplateMixin`) — no
  new conftest/helper module was needed.
- New modules (test names unchanged, pure move):
  - `test_board_cards.py` — card CRUD, per-goal databases, movement,
    reordering, listing, blocked cards (36 tests, 331 lines)
  - `test_board_history.py` — card/board history (8 tests, 130 lines)
  - `test_board_search.py` — FTS index: card/goal/comment rows,
    rebuild/bootstrap (17 tests, 224 lines)
  - `test_board_tags.py` — tags (13 tests, 153 lines)
  - `test_board_links.py` — links + cycle detection (23 tests, 243 lines)
  - `test_board_comments.py` — comments (8 tests, 101 lines)
  - `test_board_seed.py` — loop_config prompt seeding (5 tests, 136 lines)
  - `test_board_features.py` — feature CRUD/scoping/rollup/deletion
    (31 tests, 273 lines)
  - `test_board_feature_search.py` — feature FTS + pipeline indexing
    (14 tests, 204 lines)
  - `test_board_journal_mode.py` — journal_mode seam (2 tests, 72 lines)
- Deleted the original `test_board.py`.

### Verification

- Per-module counts sum to 157 (36+8+17+13+23+8+5+31+14+2), matching the
  original `Ran 157 tests ... OK`.
- `python run_tests_parallel.py`: PASS — 79 modules, 1524 tests, 0
  failures.
- No new test file exceeds 500 lines (largest: 331).

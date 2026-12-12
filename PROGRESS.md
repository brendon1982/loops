# Progress

## Goal: Split ralphman/tests/test_board_api.py — DONE (committed 42ddb90)

### This iteration

- Inventoried the 913-line `ralphman/tests/test_board_api.py` (62 tests,
  one `BoardApiTest` class with a shared ThreadingHTTPServer harness).
- Created `ralphman/tests/board_api_helpers.py` (222 lines): shared
  harness (`BoardApiTestCase`, `_request`, `UNKNOWN_ID`, `_FakeResult`,
  `_create_card`/`_move`/`_write_goal_events`/`_write_iterations`/
  `_write_progress`/`_start_fake_scheduler` helpers).
- Split the tests into 7 route-group modules (test names unchanged):
  - `test_board_api_cards.py` (265 lines) — snapshot, card CRUD, move, stop
  - `test_board_api_goal_db.py` (111) — events paging, iterations, progress
  - `test_board_api_tags.py` (135) — tag GET/POST
  - `test_board_api_links.py` (66) — links GET
  - `test_board_api_comments.py` (109) — comments GET/POST
  - `test_board_api_history.py` (113) — card/board history
  - `test_board_api_scheduler.py` (73) — /api/scheduler/* routes
- Deleted `ralphman/tests/test_board_api.py`.
- Removed `ralphman/tests/test_board_api.py` from the ALLOWLIST in
  `tests/test_file_size_guardrail.py`.
- Fixed import ordering in the new modules (runtime modules like `paths`
  must be imported *after* `board_api_helpers`, which sets up sys.path).

### Verification (all run)

- `python run_tests.py board_api --python-only`: PASS — 7 modules, 62
  tests, 0 failures (same count as before the split).
- `python run_tests.py --python-only`: PASS — 95 modules, 1556 tests,
  0 failures.
- `tests.test_file_size_guardrail`: PASS.
- All new files are under the 500-line limit.

### Final step (this iteration)

- Re-verified: `python run_tests.py board_api --python-only` → 7 modules,
  62 tests, 0 failures; `python -m unittest tests.test_file_size_guardrail`
  → OK; all new files under 500 lines.
- Committed as `42ddb90` ("Split ralphman/tests/test_board_api.py into
  per-route-group modules"). The untracked `goals/` directory contains
  goal-definition files that were never tracked in git history; left
  untracked, consistent with prior iterations.
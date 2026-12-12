# Goal: Split ralphman/tests/test_board_api.py

`ralphman/tests/test_board_api.py` is 913 lines — the largest remaining
test file. Split it into per-route-group test modules, mirroring the
`ralphman/board_api/` package layout (cards, features, goal_db,
pipeline, tags, routes/_common).

## Steps

1. Read the file in chunks; inventory the tests and shared fixtures.
2. Check how `test_board.py` was split (see `ralphman/tests/test_board_*.py`
   and any shared helper module) and follow the same conventions.
3. Move shared fixtures into a `conftest.py` or shared helper module.
4. Distribute the tests into modules like `test_board_api_cards.py`,
   `test_board_api_features.py`, etc. Keep test names unchanged.
5. Delete the original file once everything is moved.
6. Run the board API tests and confirm the same count passes as before.
7. Remove `ralphman/tests/test_board_api.py` from the ALLOWLIST in
   `tests/test_file_size_guardrail.py` (the allowlist only shrinks).
8. Update `PROGRESS.md`, commit, and output `<promise>COMPLETE</promise>`.

## Constraints

- Pure refactor: same tests, same assertions, nothing skipped or deleted.
- No new test file over 500 lines.
# Goal: Split ralphman/loop/tests/test_engine.py

`ralphman/loop/tests/test_engine.py` is 797 lines. Split it into
per-area test modules.

## Steps

1. Read the file in chunks; inventory the tests and shared fixtures.
2. Group tests by area of the v2 loop engine (e.g. iteration lifecycle,
   step handling, duplicate ladder, progress store, shutdown — adjust to
   what the tests actually cover).
3. Move shared fixtures into a `conftest.py` or shared helper module,
   matching the conventions used by the other test splits.
4. Distribute the tests into sibling modules (e.g.
   `test_engine_iteration.py`, `test_engine_steps.py`, ...). Keep test
   names unchanged.
5. Delete the original file once everything is moved.
6. Run the loop tests and confirm the same count passes as before.
7. Remove `ralphman/loop/tests/test_engine.py` from the ALLOWLIST in
   `tests/test_file_size_guardrail.py`.
8. Update `PROGRESS.md`, commit, and output `<promise>COMPLETE</promise>`.

## Constraints

- Pure refactor: same tests, same assertions, nothing skipped or deleted.
- No new test file over 500 lines.
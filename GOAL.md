# Goal: Split ralphman/agent/tests/test_runner.py

`ralphman/agent/tests/test_runner.py` is 529 lines. Split it into
per-area test modules.

## Steps

1. Read the file in chunks; inventory the tests and shared fixtures.
2. Group tests by area of the agent runner (e.g. run lifecycle, tool
   handling, error paths — adjust to what the tests actually cover).
3. Move shared fixtures into a `conftest.py` or shared helper module.
4. Distribute the tests into sibling modules (e.g.
   `test_runner_lifecycle.py`, ...). Keep test names unchanged.
5. Delete the original file once everything is moved.
6. Run the agent tests and confirm the same count passes as before.
7. Remove `ralphman/agent/tests/test_runner.py` from the ALLOWLIST in
   `tests/test_file_size_guardrail.py`.
8. Update `PROGRESS.md`, commit, and output `<promise>COMPLETE</promise>`.

## Constraints

- Pure refactor: same tests, same assertions, nothing skipped or deleted.
- No new test file over 500 lines.
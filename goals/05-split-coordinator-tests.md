# Goal: Split ralphman/tests/test_coordinator.py

`ralphman/tests/test_coordinator.py` is 1,045 lines with 32 tests. Split it
into per-area test modules, each under ~500 lines.

## Steps

1. Read the file in chunks; inventory the tests and shared fixtures.
2. Group tests by area of `ralphman/coordinator.py` (e.g. scheduling,
   goal movement, feature orchestration, watch/notification handling —
   adjust to what the tests actually cover).
3. Move shared fixtures into a `conftest.py` or helper module, matching
   the repo's existing test conventions.
4. Distribute the tests; keep test names unchanged.
5. Delete the original file once everything is moved.
6. Run the coordinator tests and confirm the same count passes as before.
7. Update `PROGRESS.md`, commit, and output `<promise>COMPLETE</promise>`.

## Constraints

- Pure refactor: same tests, same assertions, no behavior changes.
- Test count unchanged; nothing skipped or deleted.
# Goal: Split ralphman/watch_dispatcher.py

`ralphman/watch_dispatcher.py` is 895 lines with ~43 methods. Split it into
focused modules so no file exceeds ~500 lines.

## Steps

1. Read the file fully; group its methods by responsibility (e.g. watch
   registration, condition evaluation, notification delivery, lifecycle/
   cleanup — adjust to what the code actually does).
2. Split into a `ralphman/watch_dispatcher/` package or sibling modules.
   Keep the public API unchanged (re-export from `__init__.py` if you use
   a package).
3. Update imports across the repo (`search_file` for `watch_dispatcher`).
4. Run `ralphman/tests/test_watch_dispatcher.py` and the full suite; all
   must pass.
5. Verify no new module exceeds 500 lines.
6. Update `PROGRESS.md`, commit, and output `<promise>COMPLETE</promise>`.

## Constraints

- Pure refactor: no behavior or API changes.
- All existing tests must pass unchanged.
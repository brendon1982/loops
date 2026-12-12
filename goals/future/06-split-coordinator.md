# Goal: Split ralphman/coordinator.py

`ralphman/coordinator.py` is 1,037 lines with a ~34-method class. Split it
into focused modules so no file exceeds ~500 lines, before it follows
`board.py`'s trajectory.

## Steps

1. Read `ralphman/coordinator.py` fully; group its methods by
   responsibility (e.g. scheduling, goal lifecycle, feature orchestration,
   watch/notification handling — adjust to what the code actually does).
2. Split into a `ralphman/coordinator/` package or sibling modules. Keep
   the public entry points and class API unchanged (re-export from
   `__init__.py` if you use a package).
3. Update imports across the repo (`search_file` for `coordinator`).
4. Run `ralphman/tests/test_coordinator.py` (or its split successors) and
   the full suite; all must pass.
5. Verify no new module exceeds 500 lines.
6. Update `PROGRESS.md`, commit, and output `<promise>COMPLETE</promise>`.

## Constraints

- Pure refactor: no behavior or API changes.
- All existing tests must pass unchanged.
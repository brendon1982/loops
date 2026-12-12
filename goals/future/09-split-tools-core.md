# Goal: Split tools/core.py

`tools/core.py` is 827 lines (was 502 at the last audit). Split it into
focused modules so no file exceeds ~500 lines.

## Steps

1. Read `tools/core.py` fully; inventory what it contains (tool registry,
   shared helpers, schemas, dispatch — adjust to what's actually there)
   and group by responsibility.
2. Split into sibling modules under `tools/` (or a `tools/core/` package),
   keeping the public entry points used by other `tools/*` modules
   unchanged (re-export if you use a package).
3. Update imports across `tools/` (`search_file` for `core`).
4. Run `tools/test_tools.py` and any other tests importing `core`; all
   must pass.
5. Verify no new module exceeds 500 lines.
6. Update `PROGRESS.md`, commit, and output `<promise>COMPLETE</promise>`.

## Constraints

- Pure refactor: no behavior or API changes.
- All existing tests must pass unchanged.
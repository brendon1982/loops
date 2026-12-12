# Goal: Split ralphman/migrations/board_migrations.py

`ralphman/migrations/board_migrations.py` is 524 lines. Split it into
focused modules so no file exceeds ~500 lines.

## Steps

1. Read the file fully; group its contents (e.g. migration definitions
   by version range, shared helpers — adjust to what's actually there).
   Coordinate with goal 26 (registry split) if it has already landed;
   follow whatever layout it established.
2. Split into sibling modules under `ralphman/migrations/`, keeping the
   public API unchanged (re-export from `__init__.py` if you use a
   package).
3. Update imports across the repo (`search_file` for
   `board_migrations`).
4. Run `ralphman/tests/test_board_migrations.py` (or its split
   successors) and the full suite; all must pass.
5. Remove `ralphman/migrations/board_migrations.py` from the ALLOWLIST
   in `tests/test_file_size_guardrail.py`.
6. Update `PROGRESS.md`, commit, and output `<promise>COMPLETE</promise>`.

## Constraints

- Pure refactor: no behavior or API changes. Migrations must remain
  idempotent and ordered exactly as before.
- No new module over 500 lines.
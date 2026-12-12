# Goal: Split ralphman/migrations/registry.py

`ralphman/migrations/registry.py` is 546 lines. Split it into focused
modules so no file exceeds ~500 lines.

## Steps

1. Read the file fully; group its contents (e.g. registry mechanics,
   individual migration definitions or version groups, helpers — adjust
   to what's actually there). Note `ralphman/migrations/` already has
   `board_migrations.py` as a sibling; follow whatever pattern that
   split established.
2. Split into sibling modules under `ralphman/migrations/` (or a
   package), keeping the public API unchanged (re-export from
   `__init__.py` if you use a package).
3. Update imports across the repo (`search_file` for `registry`).
4. Run `ralphman/tests/test_migrations.py` (or its split successors) and
   the full suite; all must pass.
5. Remove `ralphman/migrations/registry.py` from the ALLOWLIST in
   `tests/test_file_size_guardrail.py`.
6. Update `PROGRESS.md`, commit, and output `<promise>COMPLETE</promise>`.

## Constraints

- Pure refactor: no behavior or API changes. Migrations must remain
  idempotent and ordered exactly as before.
- No new module over 500 lines.
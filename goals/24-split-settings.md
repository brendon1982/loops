# Goal: Split ralphman/settings.py

`ralphman/settings.py` is 596 lines. Split it into focused modules so no
file exceeds ~500 lines.

## Steps

1. Read the file fully; group its contents (e.g. defaults dict,
   validation, normalization, persistence/read-write, prompt text
   constants — adjust to what's actually there).
2. Split into a `ralphman/settings/` package or sibling modules. The
   public API (whatever the server, chat engine, and scheduler import)
   must stay unchanged; re-export from `__init__.py` if you use a
   package.
3. Update imports across the repo (`search_file` for
   `from ralphman.settings` / `import settings`).
4. Run `ralphman/tests/test_settings.py` (or its split successors) and
   the full suite; all must pass.
5. Remove `ralphman/settings.py` from the ALLOWLIST in
   `tests/test_file_size_guardrail.py`.
6. Update `PROGRESS.md`, commit, and output `<promise>COMPLETE</promise>`.

## Constraints

- Pure refactor: no behavior or API changes.
- No new module over 500 lines.
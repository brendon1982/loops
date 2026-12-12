# Goal: Split ralphman/loop/engine.py

`ralphman/loop/engine.py` is 714 lines — the v2 loop engine. Split it
into focused modules so no file exceeds ~500 lines.

## Steps

1. Read the file fully; group its responsibilities (e.g. run state,
   iteration execution, step/tool-call handling, duplicate ladder,
   event emission, shutdown — adjust to what's actually there).
2. Split into a `ralphman/loop/` sub-package or sibling modules. The
   engine's public entry points (whatever the scheduler calls) must stay
   unchanged; re-export from `__init__.py` if you use a package.
3. Update imports (`search_file` for how the engine is imported).
4. Run `ralphman/loop/tests/` (including `test_engine.py` or its split
   successors) and the full suite; all must pass.
5. Remove `ralphman/loop/engine.py` from the ALLOWLIST in
   `tests/test_file_size_guardrail.py`.
6. Update `PROGRESS.md`, commit, and output `<promise>COMPLETE</promise>`.

## Constraints

- Pure refactor: no behavior or API changes.
- No new module over 500 lines.
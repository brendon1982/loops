# Goal: Split ralphman/scheduler_service.py

`ralphman/scheduler_service.py` is 549 lines. Split it into focused
modules so no file exceeds ~500 lines.

## Steps

1. Read the file fully; group its responsibilities (e.g. scheduling
   loop, goal pickup, service lifecycle, helpers — adjust to what's
   actually there).
2. Split into a `ralphman/scheduler_service/` package or sibling
   modules. Keep the public entry points unchanged (re-export from
   `__init__.py` if you use a package).
3. Update imports across the repo (`search_file` for
   `scheduler_service`).
4. Run the scheduler tests (`ralphman/tests/test_scheduler.py`) and the
   full suite; all must pass.
5. Remove `ralphman/scheduler_service.py` from the ALLOWLIST in
   `tests/test_file_size_guardrail.py`.
6. Update `PROGRESS.md`, commit, and output `<promise>COMPLETE</promise>`.

## Constraints

- Pure refactor: no behavior or API changes.
- No new module over 500 lines.
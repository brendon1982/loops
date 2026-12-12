# Goal: Split ralphman/events_log.py

`ralphman/events_log.py` is 522 lines. Split it into focused modules so
no file exceeds ~500 lines.

## Steps

1. Read the file fully; group its responsibilities (e.g. event
   recording, querying/reading, retention/cleanup, schema — adjust to
   what's actually there).
2. Split into a `ralphman/events_log/` package or sibling modules. Keep
   the public API unchanged (re-export from `__init__.py` if you use a
   package).
3. Update imports across the repo (`search_file` for `events_log`).
4. Run any events-log tests and the full suite; all must pass.
5. Remove `ralphman/events_log.py` from the ALLOWLIST in
   `tests/test_file_size_guardrail.py`.
6. Update `PROGRESS.md`, commit, and output `<promise>COMPLETE</promise>`.

## Constraints

- Pure refactor: no behavior or API changes.
- No new module over 500 lines.
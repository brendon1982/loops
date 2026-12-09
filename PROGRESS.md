# Progress — Goal 04: Freeze v1 — make ralph/ a true island

## Done

- **Isolation audit (step 1):**
  - Inbound: no module outside `ralph/` and `tests/` imports the `ralph`
    package. `tests/` is v1's own test suite and must import it (v1's
    tests pass untouched). `ralph_feeder.py` verified: it puts
    `ralphman/` on `sys.path` and does `import settings as
    loop_settings` — it never imports `ralph`. Clean.
  - Outbound: `ralph/` has 8 `tools.*` imports (`__init__.py`, `api.py`,
    `cli.py`, `duplicates.py`, `iteration.py`, `main.py`), introduced by
    commit `61d6a29` ("Split tools registry...") *before* this goal.
    Per GOAL.md step 4 ("fix the other side or document the exception —
    never edit v1 to pass the test"), these are **documented as
    grandfathered exceptions** in the guard test. `ralph/` was not
    modified.

- **Guard test:** `tests/test_v1_island.py` (5 tests, AST-based so
  docstrings/comments don't produce false positives):
  - Inbound: nothing outside `ralph/` and `tests/` imports `ralph`.
  - Outbound: nothing inside `ralph/` imports `shared`, `ralphman`, or
    the loop package (`ralphman.loop`).
  - Outbound: `tools` imports inside `ralph/` are allowed only in the
    grandfathered files; any new one fails.
  - A drift check keeps the grandfathered list in sync with reality.

- **Documentation:** README.md gained a "The v1 freeze" section
  (island rule, guard test, the grandfathered `tools/` exception, and
  "do not modify `ralph/` — future changes go to `ralphman/loop/`").
  The Files table entry for `ralph/` was updated to match.

- **`ralph/` untouched:** `git status ralph/` is clean; v1 is
  byte-identical to before this goal.

## Verification

- `python -m unittest tests.test_v1_island` — 5 tests OK.
- v1's own suite (`tests/`) passes untouched.
- Full suite via `run_tests.py --python-only`: tests, feeder, tools,
  ralphman, loop all PASS. (One `ralphman` chat-endpoint test is
  occasionally flaky under full-suite load; it passes in isolation and
  on re-run, and is unrelated to this goal.)

## Notes for future iterations

- The goal is complete. If a new goal arrives, remember the freeze:
  `ralph/` is read-only; the guard test enforces it.

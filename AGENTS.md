# AGENTS.md — Project Conventions

Standing guidance for any agent working in this repository. This file
complements the base system prompt (tool usage, work loop, promise
markers); it does not repeat it. Follow these conventions in every task.

## File size limit

- No new Python file may exceed **500 lines**.
- When you must edit a Python file that is already over 500 lines, prefer
  splitting it as part of the change if the goal allows (e.g. extract a
  cohesive module, package, or mixin).
- A grandfathered allowlist exists for legacy files that are temporarily
  exempt; an enforcement test (added by goal 11) checks new files against
  the limit and the allowlist. Do not add new entries to the allowlist.
- The size limit is enforced by `tests/test_file_size_guardrail.py`, which
  fails the suite if any Python file exceeds 500 lines unless it is in the
  allowlist. The allowlist only shrinks: remove entries as the
  corresponding split goals land.
- When splitting, keep it mechanical: move code without changing behavior
  (see pure-refactor discipline below).

## Pure-refactor discipline

When a goal says "pure refactor", all of the following must hold:

- **No behavior changes** — the code must do exactly what it did before.
- **No API changes** — public names, signatures, and module paths stay
  intact; re-export moved symbols if needed so existing imports keep
  working.
- **Test count unchanged** — no tests added, removed, skipped, or
  deleted; the same tests run before and after.
- **All existing tests must pass** — a failing test means the refactor
  changed behavior; fix the refactor, not the test.
- Verify with the full test suite before completing, not just the tests
  you expect to be affected.

## Test discipline

- Run the **narrowest useful test first** (the specific test file or test
  covering your change) to get fast feedback.
- Run the **full suite before completing** the goal; a narrow test
  passing is not sufficient evidence on its own.
- **Never weaken an assertion to make a test pass** — never delete,
  skip, loosen, or rewrite a test's expectations just to get green. If a
  test fails, diagnose whether the code or the test is wrong and fix
  accordingly.
- Use the project's test runner (`run_tests.py` / `run_tests_parallel.py`)
  rather than ad-hoc invocations when running the full suite.

## Commit hygiene

- Commit **only when the goal is fully achieved and verified** — never
  mid-work, never with failing tests, never to checkpoint partial
  progress.
- Write a **concise, descriptive commit message** (e.g. what was split or
  changed and why it is safe).
- **Never push to a remote** or publish anything; a local commit is
  sufficient.
- Leave the workspace in a state the next iteration can verify:
  uncommitted work in progress is fine between iterations, but the tree
  should not be left broken.

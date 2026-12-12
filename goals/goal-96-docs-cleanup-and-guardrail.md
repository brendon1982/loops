# Goal 96 — Remove goal-number references from docs, then add a guardrail

## Context

~800 comments and docstrings across the repo reference historical goal
numbers that no longer map to anything (see goal 92 for the
convention). Goals 93-95 clean the code areas. This goal finishes the
job: the docs, then a guardrail so the cleanup sticks.

Doc areas:

- `GOAL.md` — the current goal file; references to other goals in its
  body (e.g. "the dispatcher (Goal 29) invokes"). Note: GOAL.md is
  consumed by the feeder and may be overwritten when the next goal
  file is promoted — check whether it is still the active goal file
  before editing, and if it has been replaced, skip it and note that
  in the commit message.
- `README.md`, `ralphman/README.md` — any numbered references.
- `investigations/` — ~20 references across the design/plan docs
  (`js-test-harness-exit-hang-and-runs-stall.md`,
  `time_tools_modules.py`, `jsdiag/README.md`, etc.). These are
  historical records: prefer rewriting to describe the work without
  the number over deleting content.

## What to do

### 1. Clean the docs

    grep -rniE "goal[ _-]?[0-9]{1,3}\b" --include="*.md" --include="*.py" \
      GOAL.md README.md ralphman/README.md investigations/

Rewrite each reference per the goal 92 convention: keep the intent,
drop the number. For investigations docs, the goal number is often the
only identifier of a historical effort — if removing it makes the
document unintelligible, rewrite as "a past effort to ..." rather than
leaving a dangling number.

### 2. Add a guardrail test

Following the `tests/test_file_size_guardrail.py` pattern, add
`tests/test_comment_reference_guardrail.py` that:

- Scans all tracked `.py`, `.js`, and `.md` files (excluding `goals/`,
  `.ralph/`, `.git/`, `__pycache__/`, and this test file itself) for
  the pattern `goal[- _]?[0-9]{1,3}\b` (case-insensitive) in comments,
  docstrings, and markdown prose.
- Fails with a message naming each offending file:line and pointing at
  the AGENTS.md convention.
- Keep it simple: a regex over file contents is fine; do not build an
  AST-based comment extractor unless the regex produces too many false
  positives (e.g. legitimate uses of "goal" followed by a number that
  are not references — document any allowlist decisions in the test
  docstring).

The guardrail must hard-fail on violations — no graceful skip.

### 3. Verify

- The doc grep returns zero matches.
- The new guardrail test passes on the cleaned tree, and fails when a
  violation is introduced (verify manually, then remove the
  violation).
- Full suite green via `run_tests.py` / `run_tests_parallel.py`.

## Constraints

- Docs are prose: no behavior changes possible, but do not delete
  historical content — rewrite it.
- Do not touch code areas owned by goals 93-95; if the guardrail finds
  stragglers there, fix them (they should be zero by now) rather than
  allowlisting.
- Never delete, skip, or fold a test.

## Done when

- Zero goal-number references remain in docs.
- The guardrail test exists, passes, and demonstrably fails on a
  planted violation.
- Full suite green. Commit with a concise message naming both the doc
  cleanup and the guardrail.

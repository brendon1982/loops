# Goal 94 — Remove goal-number references from ralphman/ tests and static JS

## Context

~800 comments and docstrings across the repo reference historical goal
numbers that no longer map to anything (see goal 92 for the convention
this cleanup follows). This goal covers two areas owned by no other
cleanup goal:

- `ralphman/tests/` — ~226 references, the largest concentration.
  Mostly 1-3 per file across many test modules, plus the JS test
  harnesses (`chat.test.js` ~18, `board-goal-dialog.test.js` ~10).
- `ralphman/static/js/` — ~96 references in the UI code
  (`board.js` ~18, `board-goal-dialog.js` ~18, `chat.js` ~10,
  `chat-messages.js`, `events.js`, `api.js`, ...).

## What to do

### 1. Find every reference

Run (from the repo root):

    grep -rniE "goal[ _-]?[0-9]{1,3}\b" --include="*.py" --include="*.js" \
      ralphman/tests/ ralphman/static/

Also catch hyphenated/padded/compound variants (`goal-01`,
`goal 13/14`, `goal 28+`) with a looser second pass
(`goal[- _]?[0-9]`).

### 2. Rewrite, do not strip

Same discipline as goal 93:

- **Pure provenance** — delete the number parenthetical, keep the
  meaningful part.
- **Informational** — rewrite to describe the behavior without the
  number. In tests, comments like "Regression (goal 23): the runner
  must resolve the shell triple" should keep the regression
  description and lose the number ("Regression: the runner must
  resolve the shell triple").
- **Test names/docstrings**: if a test's docstring cites a goal number
  as its origin, rewrite the docstring to describe the scenario. Never
  change a test's name, assertions, or skip status.
- Cosmetic filenames like `"goal-1.db"` used as temp paths in tests
  may stay or be renamed to something neutral (e.g. `"test-goal.db"`)
  — your call, but be consistent and note it in the commit message.

### 3. Verify

- Both greps from step 1 return zero matches.
- Full suite green via `run_tests.py` / `run_tests_parallel.py`,
  including the JS test harness if it runs in the suite.
- Test count unchanged; no assertion, test name, or skip was altered.

## Constraints

- Pure comment/docstring hygiene: no behavior changes.
- Do not touch `ralphman/` production modules, `tools/`, `shared/`, or
  docs — other goals own those.
- Never delete, skip, or fold a test; never weaken an assertion.
- Keep touched files under the 500-line limit (AGENTS.md).

## Done when

- Zero goal-number references remain in `ralphman/tests/` and
  `ralphman/static/`.
- Full suite green. Commit with a concise message naming both areas.

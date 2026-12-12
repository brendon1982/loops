# Goal 95 — Remove goal-number references from tools/, shared/, and root tests

## Context

~800 comments and docstrings across the repo reference historical goal
numbers that no longer map to anything (see goal 92 for the convention
this cleanup follows). This goal covers the remaining non-doc areas:

- `tools/` — ~74 references (`core.py`, `watch_support.py`,
  `goal_watch.py`, `test_goal_watch.py`, `test_chat_rename.py`,
  `review_registry.py`, `feature_tools.py`, `db_template.py`,
  `verify_log_exporter.py`, and others).
- `shared/` — ~4 references (`tests/test_shared_helpers.py` and
  friends).
- `tests/` (root) — ~8 references.
- `ralph/` — ~1 reference.

## What to do

### 1. Find every reference

Run (from the repo root):

    grep -rniE "goal[ _-]?[0-9]{1,3}\b" --include="*.py" tools/ shared/ tests/ ralph/

Also catch hyphenated/padded/compound variants (`goal-01`,
`goal 13/14`) with a looser second pass (`goal[- _]?[0-9]`).

### 2. Rewrite, do not strip

Same discipline as goals 93/94:

- **Pure provenance** — delete the number parenthetical, keep the
  meaningful part.
- **Informational** — rewrite to describe the behavior without the
  number. Example: `tools/db_template.py`'s "one template database per
  test class" pattern description should keep the pattern and lose
  "(goal 05)".
- **Test names/docstrings**: rewrite origin-citing docstrings to
  describe the scenario. Never change a test's name, assertions, or
  skip status.
- Cosmetic filenames like `"goal-1.db"` used as temp paths may stay or
  be renamed to something neutral — be consistent and note it in the
  commit message.

### 3. Verify

- The grep from step 1 returns zero matches.
- Full suite green via `run_tests.py` / `run_tests_parallel.py`.
- Test count unchanged; no assertion, test name, or skip was altered.

## Constraints

- Pure comment/docstring hygiene: no behavior changes.
- Do not touch `ralphman/`, docs, or `goals/` — other goals own those.
- Never delete, skip, or fold a test; never weaken an assertion.
- Keep touched files under the 500-line limit (AGENTS.md).

## Done when

- Zero goal-number references remain in `tools/`, `shared/`, root
  `tests/`, and `ralph/`.
- Full suite green. Commit with a concise message.

# Goal 93 — Remove goal-number references from ralphman/ core modules

## Context

~800 comments and docstrings across the repo reference historical goal
numbers that no longer map to anything (see goal 92 for the convention
this cleanup follows). This goal covers the `ralphman/` production
packages and modules — roughly 300 references — excluding `ralphman/
tests/` and `ralphman/static/` (goals 94/95) and docs (goal 96).

Densest areas (from a fresh scan; re-verify with the grep below):
`ralphman/coordinator/` (~46), `ralphman/migrations/` (~38),
`ralphman/board_api/` (~29), `ralphman/events_log/` (~22),
`ralphman/watch_dispatcher/` (~21), `ralphman/scheduler.py` (~21),
`ralphman/scheduler_service.py` (~18), `ralphman/chat_engine.py` (~18),
`ralphman/chat_classifier.py` (~17), `ralphman/chat_api.py` (~17),
`ralphman/chat_consumer.py` (~16), plus a long tail (agent/, loop/,
board/, paths.py, server.py, settings/, turns.py, sse.py, etc.).

## What to do

### 1. Find every reference

Run (from the repo root):

    grep -rniE "goal[ _-]?[0-9]{1,3}\b" --include="*.py" ralphman/ \
      | grep -v __pycache__ | grep -v "^ralphman/tests/" | grep -v "^ralphman/static/"

Also catch hyphenated and padded variants the regex above may miss
(`goal-01`, `goal 13/14`, `goal 28+`, `pre-goal-18`) by eyeballing the
results and doing a second pass with a looser pattern
(`goal[- _]?[0-9]`).

### 2. Rewrite, do not strip

For each reference, read the surrounding comment and choose:

- **Pure provenance** ("Section extracted from server.py (goal 11
  refactor)") — delete the number parenthetical; keep the meaningful
  part ("extracted from the server monolith").
- **Informational** — the number carries real content and must be
  rewritten to describe the behavior without it. Known examples:
  - `ralphman/board/cards.py`: "the verbatim pre-goal-18 default
    prompt" — a behavioral marker for a migration edge case. Rewrite
    to describe the prompt version/era without the number.
  - "goal 27 taxonomy" (watch topics in `board_api/`) — rewrite to
    name the convention ("internal watch topics") without the number.
  - Any comment where the number is the *only* content — delete the
    whole comment if it adds nothing, or rewrite it to state the fact.

Never leave a comment that is now meaningless ("(goal )", "the goal
refactor"), and never invent a replacement number.

### 3. Verify

- The grep from step 1 returns zero matches for `ralphman/` (excluding
  tests/ and static/).
- Full suite green via `run_tests.py` / `run_tests_parallel.py`.
- Test count unchanged; no test was edited except to remove a goal
  number from a comment/docstring inside it (assertions untouched).

## Constraints

- Pure comment/docstring hygiene: no behavior changes, no API changes.
- Do not touch `ralphman/tests/`, `ralphman/static/`, `tools/`,
  `shared/`, or docs — other goals own those.
- Do not delete or weaken any test or assertion.
- Keep touched files under the 500-line limit (AGENTS.md).

## Done when

- Zero goal-number references remain in `ralphman/` production code.
- Informational references were rewritten with intent preserved, not
  mechanically deleted.
- Full suite green. Commit with a concise message naming the areas
  covered.

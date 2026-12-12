# Goal: Create AGENTS.md with project conventions

Create a root-level `AGENTS.md` file capturing the project's coding
conventions. This file will later be injected into loop and chat system
prompts (goal 10), so it must be written as standing guidance for an
agent, not as notes for humans.

## Content

Write `AGENTS.md` (repo root) with short, bulleted sections. Keep the
whole file under ~120 lines. Cover:

1. **File size limit** — no new Python file over 500 lines; when a file
   you must edit is already over the limit, prefer splitting it as part
   of the change if the goal allows. Note that a grandfathered
   allowlist exists (goal 11 adds the enforcement test).
2. **Pure-refactor discipline** — when a goal says "pure refactor": no
   behavior changes, no API changes, test count unchanged, nothing
   skipped or deleted, all existing tests must pass.
3. **Test discipline** — run the narrowest useful test first, then the
   full suite before completing; never weaken an assertion to make a
   test pass.
4. **Commit hygiene** — commit only when the goal is fully achieved and
   verified; concise descriptive message; never push to a remote.

## Steps

1. Skim `PROMPT.md` and `shared/prompts.py` so AGENTS.md complements
   rather than duplicates the base prompt.
2. Write `AGENTS.md`.
3. Update `PROGRESS.md`, commit, and output `<promise>COMPLETE</promise>`.

## Constraints

- Documentation only; no code changes.
- Keep it short — this file is injected into every prompt later.
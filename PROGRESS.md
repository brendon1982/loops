# Progress

## Iteration: Create AGENTS.md

- Skimmed `PROMPT.md` and `shared/prompts.py` to ensure AGENTS.md complements
  rather than duplicates the base prompt (tool usage, work loop, promise
  markers, progress record are left to the base prompt).
- Wrote root-level `AGENTS.md` (~55 lines, well under the ~120-line cap) with
  bulleted sections covering:
  1. File size limit (500-line cap for new Python files, split-when-editing
     guidance, grandfathered allowlist noted, goal 11 enforcement test).
  2. Pure-refactor discipline (no behavior/API changes, test count unchanged,
     nothing skipped/deleted, all tests pass).
  3. Test discipline (narrowest test first, full suite before completing,
     never weaken assertions).
  4. Commit hygiene (commit only when done and verified, concise message,
     never push).
- Documentation only; no code changes.

## Next step

- Commit the change and complete the goal.

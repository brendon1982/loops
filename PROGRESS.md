# Goal 96 — Progress

## Done

- Confirmed GOAL.md is still the active goal 96 file (not yet replaced
  by the feeder), so it was left as-is per the goal's own note; its
  remaining goal-number mentions are the goal's own body text.
- Cleaned all goal-number references in docs and stragglers:
  - `investigations/`: code-tools-demo-registration.md,
    code-tools-demo-symbol-at.md, code-tools-demo-wrap-node.md,
    helper-adoption-recon/{INDEX,board-goal-dialog,board-pipeline,feeder}.md,
    js-test-harness-exit-hang-and-runs-stall.md, jsdiag/README.md,
    search-file-e2e/{README.md,e2e_search_file_harness.py},
    time_tools_modules.py — rewritten to describe the work without the
    number (e.g. "goal 1 in INDEX.md" -> "the first slice in INDEX.md",
    "goal-03 WIP work" -> "WIP work", "Goal 43 acceptance criteria" ->
    "the acceptance criteria"). No content deleted.
  - Stragglers outside the doc areas (comments only): ralphman/static/
    css/{board,chat,layout,lists}.css, partials/{view-board,view-events}.html,
    tests/fixtures/code_tools/queries_sample.js.
- Added `tests/test_comment_reference_guardrail.py`: scans all tracked
  .py/.js/.md files (excluding goals/, .ralph/, .git/, __pycache__/,
  GOAL.md, and itself) for `goal[- _]?[0-9]{1,3}\b` case-insensitive;
  fails naming each offending file:line and pointing at the AGENTS.md
  convention. No allowlist.

## Verification

- `grep -rniE "goal[ _-]?[0-9]{1,3}\b" --include="*.md" --include="*.py"
  GOAL.md README.md ralphman/README.md investigations/` returns zero
  matches outside GOAL.md's own body.
- Guardrail passes on the cleaned tree; planted `// planted violation:
  goal 12` in README.md made it fail with the file:line, then the
  violation was removed and it passed again.
- Full suite green: `python run_tests_parallel.py` -> PASS, 1968 tests,
  0 failures (154 modules).

## Next

- Commit.

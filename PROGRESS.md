# Progress — Goal 16: Rename code_find_* to code_search_*

## Done this iteration

- Applied repo-wide sed replacements across all 51 affected files
  (excluding `.ralph`, `__pycache__`, `.git`, `.dup-lint`, `ralphman/data`,
  GOAL.md, PROGRESS.md):
  - `code_find_def` → `code_search_def`, `code_find_node` → `code_search_node`
  - `codeFindDef` → `codeSearchDef`, `codeFindNode` → `codeSearchNode`
  - `code-find-def` → `code-search-def`, `code-find-node` → `code-search-node`
  - `CODE_FIND_*` → `CODE_SEARCH_*`, `RALPH_CODE_FIND_*` → `RALPH_CODE_SEARCH_*`
  - `FIND_DEF_`/`FIND_NODE_` → `SEARCH_DEF_`/`SEARCH_NODE_`
  - `FindDef`/`FindNode` → `SearchDef`/`SearchNode`, `Find-def`/`Find-node` →
    `Search-def`/`Search-node`, `find_def`/`find_node` → `search_def`/`search_node`
- Renamed investigation docs with `git mv`:
  - `investigations/code-tools-demo-find-def.md` → `...-search-def.md`
  - `investigations/code-tools-demo-find-node.md` → `...-search-node.md`
- Updated `ralphman/data/settings.json` (reviewPipeline[0]/[1] systemPrompt,
  chatSystemPrompt, loopPrompt) — verified valid JSON, 10 new-name occurrences,
  zero old-name occurrences.
- Updated live data in `ralphman/data/board.db` (loop_config.prompt,
  pipeline_steps.system_prompt) via SQL REPLACE — zero old-name rows remain.
- Verification (all run this iteration):
  - Grep for old names across repo (excluding .ralph, __pycache__, .git,
    .dup-lint, data, GOAL.md, PROGRESS.md): zero hits.
  - `python run_tests.py`: VERDICT PASS — python 172 modules / 2122 tests /
    0 failures; js 19 files / 0 failed.
  - `DEFAULT_PROMPT` lists `code_search_def` and `code_search_node`, no
    `code_find` references.
  - Dispatch smoke test: `_code_dispatch('code_search_def', ...)` returns
    correct results (e.g. SchedulerService in tests/fixtures/code_tools);
    `_code_dispatch('code_search_node', {'kind': 'todo_comment', ...})` works.

## Current state

- Rename is complete and verified. All changes are uncommitted (staged renames
  from the previous iteration plus unstaged content edits).

## Next step

1. Commit all workspace changes with a concise message (e.g. "Rename
   code_find_def/code_find_node tools to code_search_def/code_search_node"),
   then output COMPLETE.
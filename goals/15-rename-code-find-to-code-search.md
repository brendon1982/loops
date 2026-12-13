# Goal 15 — Rename code_find_* to code_search_*

## Problem

The Tree-sitter tools `code_find_def` and `code_find_node` use "find" in
their names, which doesn't advertise their search capability. Agents
observe that these tools are rarely used, preferring `search_file` +
`read_file` instead. Renaming to `code_search_def` and `code_search_node`
makes the search capability discoverable from the tool name alone.

## Scope

Rename two tools:
- `code_find_def` → `code_search_def`
- `code_find_node` → `code_search_node`

The other four code tools (`code_outline`, `code_symbol_at`,
`code_edit_node`, `code_wrap_node`) keep their names.

## What to do

### 1. Rename the tool modules and constants

- `tools/code_find_def.py` → `tools/code_search_def.py`
  - `TOOL_NAME = "code_search_def"`
  - Update the function name if it's `code_find_def` → `code_search_def`
  - Update `DEFAULT_MAX_RESULTS`, `DEFAULT_MAX_BYTES` constant names if
    they contain "find_def"
- `tools/code_find_node.py` → `tools/code_search_node.py`
  - `TOOL_NAME = "code_search_node"`
  - Update the function name if it's `code_find_node` → `code_search_node`
  - Update `DEFAULT_MAX_RESULTS` constant name if it contains "find_node"

### 2. Update `tools/core/registry_names.py`

- Rename imports: `CODE_FIND_DEF_SPEC` → `CODE_SEARCH_DEF_SPEC`,
  `CODE_FIND_NODE_SPEC` → `CODE_SEARCH_NODE_SPEC`
- Update `CODE_TOOL_SPECS` and `READONLY_CODE_TOOL_SPECS` lists
- Update `CODE_TOOLS` frozenset (derived from spec names, should update
  automatically)

### 3. Update `tools/core/code_dispatch.py`

- Rename imports from the new module paths
- Update the dispatch branches: `if name == "code_find_def"` →
  `if name == "code_search_def"`, same for `code_find_node`
- Update keyword argument names if they contain "find_def"/"find_node"
  (e.g. `code_find_def_max_results` → `code_search_def_max_results`)

### 4. Update settings and CLI

- `ralph/cli.py`: rename CLI flags and env vars:
  - `RALPH_CODE_FIND_DEF_MAX_RESULTS` → `RALPH_CODE_SEARCH_DEF_MAX_RESULTS`
  - `RALPH_CODE_FIND_DEF_MAX_BYTES` → `RALPH_CODE_SEARCH_DEF_MAX_BYTES`
  - `RALPH_CODE_FIND_NODE_MAX_RESULTS` → `RALPH_CODE_SEARCH_NODE_MAX_RESULTS`
  - Update argparse flag names and help text
- `ralphman/loop/settings.py`: rename settings fields if they contain
  "find_def"/"find_node"
- `ralphman/coordinator/defaults.py`: update settings key mappings
- `ralphman/scheduler_service/loop_runner.py`: update settings builder

### 5. Update prompt text

- `shared/prompts.py`: update DEFAULT_PROMPT tool list and code-tools
  paragraph to use the new names
- `ralphman/settings/defaults.py`: update `loopPrompt` default and
  `REVIEW_TOOL_GUIDANCE` (if it references the old names)
- `ralphman/data/settings.json`: update the live `loopPrompt` and
  `reviewPipeline` step prompts if they reference the old names
- `ralph/PROMPT.md` (workspace file): update if it references the old
  names (it currently doesn't mention code tools, but check)

### 6. Update tests

- Rename test files:
  - `tests/test_code_tools_find_def.py` → `tests/test_code_tools_search_def.py`
  - Any test file referencing `code_find_node`
- Update all test assertions that reference the old tool names
- Update `ralphman/loop/tests/test_api.py` (references tool names)
- Update any test that checks dispatch routing for the old names

### 7. Update intent signatures (if applicable)

Check `tools/intent/signature.py` — the `intent_signature` function
falls through to `f"other:{name}"` for unrecognized tools, so the rename
should work without changes. But verify that no intent logic special-cases
`code_find_def` or `code_find_node`.

### 8. Backward compatibility (optional, decide)

Consider whether to keep backward-compatible aliases:
- Option A: Hard rename. Old names stop working. Cleanest, but breaks
  any saved prompts or settings that reference the old names.
- Option B: Accept both names in dispatch (alias `code_find_def` →
  `code_search_def`). More forgiving during transition.

Recommendation: Option A (hard rename). The tools were introduced very
recently (Dec 12), so there's minimal backward-compatibility burden.
The prompt text and settings are updated in the same goal.

## Constraints

- This is a mechanical rename: no behavior changes.
- All existing tests must pass (after renaming).
- Follow AGENTS.md: no goal/file numbers in comments, full test suite
  before completing.
- The rename must be consistent across all files: modules, dispatch,
  settings, prompts, tests.

## Verification

- `python run_tests.py` (full suite) passes.
- Grep the entire repo for "code_find_def" and "code_find_node" — zero
  hits (excluding .ralph logs and git history).
- Build a loop system prompt and verify it lists `code_search_def` and
  `code_search_node`.
- Call `code_search_def` through the dispatch and verify it works.
# PROGRESS

## Goal: `code_find_def` tool — COMPLETE

Built the `code_find_def` tool on top of the code-tools foundation
(goal 33). Additive only; no existing tool, registry, or shared utility
was modified.

### What was added

- `tools/code/defs.py` — shared definition-walking helpers
  (`definition_name`, `qualified_name`, `iter_definitions` with
  decorated-definition unwrapping). New module; existing tools keep
  their private copies.
- `tools/code_find_def.py` — the tool. Exports `TOOL_NAME`, `TOOL_SPEC`,
  and `code_find_def(name, workspace, path=None, ...)`.
  - Matches `class_definition` / `function_definition` nodes (methods
    and decorated definitions included) by exact name on the name node;
    no substring/fuzzy matching.
  - Optional `path` restricts to one file or directory; omitted means
    the whole workspace.
  - Skips `__pycache__`, `.venv`, `venv`, `node_modules`, `.git`,
    `vendor`, `vendored`, `third_party` (same list as the file-size
    guardrail test).
  - Output: `qualified_name  path:start-end` per match, sorted by path
    then line; capped at `max_results` (`codeFindDefMaxResults`,
    default 20) and bounded by `max_bytes` (`codeFindDefMaxBytes`,
    default 102400), each with a truncation marker reporting the true
    total.
  - Files with syntax errors are skipped silently but counted; a
    "Skipped N file(s) with syntax errors." note is appended.
  - No-match error is actionable: "No definition named 'X' found.
    Check spelling, or use code_find_node to search by structure."
  - Parses via the foundation cache (`tools.code.get_tree`); no direct
    `tree_sitter` import.
- `tests/fixtures/code_tools/defs_sample.py` — fixture with a class,
  methods, standalone/decorated functions, and decoy variables
  (`FooConfig`, `quux_helper`, `FooRegistry`).
- `tests/test_code_tools_find_def.py` — 18 tests: exact matches with
  qualified names and ranges, decoys not matched, no substring
  matching, `path` restriction (file, directory, escape, missing),
  actionable no-match error, syntax-error skip note, result cap and
  byte budget, and a <2s whole-workspace performance test.
- `investigations/code-tools-demo-find-def.md` — demo output for
  `EventLog`, `SchedulerService`, `run`, `code_outline`, `get_tree`.

### Verification

- `python -m unittest tests.test_code_tools_find_def` — 18/18 pass.
- `python run_tests.py` — VERDICT: PASS (128 modules, 1617 tests,
  0 failures; js 18 files, 0 failed).
- Tool is NOT registered in any registry (per goal step 5).

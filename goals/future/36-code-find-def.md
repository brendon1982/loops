# Goal: `code_find_def` tool — where is a symbol defined?

Build the `code_find_def` tool on top of the code-tools foundation
(goal 33). This goal adds new modules only; it changes no existing
behavior.

## What the tool does

`code_find_def(name)` answers "where is `X` defined?": searches the
workspace's Python files for definition nodes (classes, functions,
methods) whose name matches, and returns each definition's qualified
name, file path, and line range. Resolved by node type, not substring
— `SchedulerService` must not match `scheduler_service_config`.

## Design requirements (optimized for a small model)

- Parameters: `name` (string). Optional `path` (string) to restrict
  the search to one file or directory; when omitted, search the whole
  workspace.
- Scope rules (pin these down in the implementation):
  - Match definition nodes only: `class_definition`,
    `function_definition` (including methods and decorated
    definitions).
  - Exact name match on the definition's name node. No fuzzy matching,
    no prefix matching in v1.
  - Search skips `__pycache__`, `.venv`, `venv`, `node_modules`,
    `.git`, `vendor`, `vendored`, `third_party` (same exclusion list
    as `tests/test_file_size_guardrail.py`).
- Output format: one line per match, compact:
  `qualified_name  path:start-end`, e.g.
  `SchedulerService::run  ralphman/scheduler.py:23-40`.
  Sorted by path then line. Cap results at `codeFindDefMaxResults`
  (goal 42, default 20) with a truncation marker reporting the true
  total. Output is also bounded by `codeFindDefMaxBytes` (goal 42,
  default 102400).
- Error behavior (every error message must include an actionable next
  step):
  - No matches: "No definition named 'X' found. Check spelling, or
    use code_find_node to search by structure."
  - Files with syntax errors are skipped silently but counted; if any
    were skipped, append a note: "Skipped N file(s) with syntax
    errors."
- Performance budget: a whole-workspace search must complete in under
  2 seconds (the repo is small; if it is slower, add a file-count cap
  with a clear message).

## Steps

1. Create `tools/code_find_def.py` exporting `TOOL_NAME`, `TOOL_SPEC`,
   and the implementation. Keep under 500 lines; share tree-walking
   helpers via `tools/code/` modules.
2. Implement: walk the target path(s), parse each `.py` file via the
   foundation cache, collect matching definition nodes, build
   qualified names, format output.
3. Write tests (`tests/test_code_tools_find_def.py`) using the
   committed fixtures from goal 33 plus a new fixture
   `tests/fixtures/code_tools/defs_sample.py` (a file with a class,
   methods, standalone functions, and a decoy variable named similarly
   to a class, e.g. `FooConfig = 1` next to `class Foo`). Assert:
   - Exact matches found with correct qualified names and ranges.
   - The decoy variable is NOT matched.
   - `path` restriction works.
   - No-match error message is actionable.
4. Run the narrowest tests first, then the full suite
   (`run_tests.py`). All must pass.
5. Do NOT register the tool in any registry yet.
6. Write a short demo: run the tool against real symbols in the repo
   (e.g. `EventLog`, `SchedulerService`) and save output to
   `investigations/code-tools-demo-find-def.md`.
7. Update `PROGRESS.md`, commit, and output
   `<promise>COMPLETE</promise>`.

## Constraints

- Additive only: do not modify any existing tool, registry entry, or
  shared utility. All existing tests must pass unchanged.
- Do not add entries to the file-size allowlist. Every new file under
  500 lines.
- Do not import `tree_sitter` directly; use the foundation's adapter.
- Python only for this goal.
# Goal: `code_symbol_at` tool — what definition encloses a line?

Build the `code_symbol_at` tool on top of the code-tools foundation
(goal 33). This goal adds new modules only; it changes no existing
behavior.

## What the tool does

`code_symbol_at(path, line)` answers "what am I looking at?": given a
1-based line number, return the chain of enclosing definitions
(class > method > function) plus the innermost definition's name,
kind, and line range. This turns a stack-trace line or a test failure
line into instant context.

## Design requirements (optimized for a small model)

- Parameters: `path` (string), `line` (integer, 1-based). No language
  parameter — auto-detected from extension.
- Output format: compact and predictable:
  ```
  line 42 is inside:
    class SchedulerService (10-85)
      method SchedulerService::run (23-40)
  ```
  Indented by nesting depth. If the line is not inside any definition
  (e.g. module-level code), say so explicitly:
  "line 5 is module-level code (not inside any definition)".
- Error behavior (every error message must include an actionable next
  step):
  - Line out of range: "line 9999 is beyond the end of the file
    (N lines). Use code_outline to see the file's structure."
  - Unsupported extension / file not found / syntax errors: same
    patterns as `code_outline` (goal 34).
- Performance budget: under 50 ms for a 500-line file.

## Steps

1. Create `tools/code_symbol_at.py` exporting `TOOL_NAME`, `TOOL_SPEC`
   (same dict shape as other tool specs), and the implementation.
   Keep under 500 lines; share helpers with `code_outline` via
   `tools/code/` modules if useful (but do not modify goal 34's
   module's public behavior).
2. Implement using the foundation: `get_tree(path)`, then
   `descendant_for_point_range` (or equivalent via the adapter) at the
   requested line, walk up parents collecting definition nodes.
3. Write tests (`tests/test_code_tools_symbol_at.py`) using the
   committed fixtures from goal 33:
   - A line inside a method returns the full class > method chain.
   - A line inside a standalone function returns just the function.
   - A module-level line reports "not inside any definition".
   - Out-of-range line produces the actionable error.
   - `broken.py` reports syntax errors with line numbers.
4. Run the narrowest tests first, then the full suite
   (`run_tests.py`). All must pass.
5. Do NOT register the tool in any registry yet.
6. Write a short demo: run the tool against a few real lines from
   `ralphman/scheduler.py` (pick lines inside a class, inside a
   method, and at module level) and save output to
   `investigations/code-tools-demo-symbol-at.md`.
7. Update `PROGRESS.md`, commit, and output
   `<promise>COMPLETE</promise>`.

## Constraints

- Additive only: do not modify any existing tool, registry entry, or
  shared utility. All existing tests must pass unchanged.
- Do not add entries to the file-size allowlist. Every new file under
  500 lines.
- Do not import `tree_sitter` directly; use the foundation's adapter.
- Python only for this goal.
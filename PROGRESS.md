# Progress

## Goal 35: `code_symbol_at` tool — status: COMPLETE

### Done this iteration

- **`tools/code_symbol_at.py`** (new, ~220 lines): exports `TOOL_NAME`,
  `TOOL_SPEC`, and `code_symbol_at(path, line, workspace)`. Uses the
  foundation only (`get_tree`, `language_for_path`, `node_range`,
  `node_text`, `parse_errors`); no direct `tree_sitter` import. Finds
  the enclosing chain via `descendant_for_point_range` on the root node,
  walks up parents, unwraps `decorated_definition` to its inner
  function/class (with dedupe of the wrapper/inner pair). Output is
  indented by nesting depth; module-level lines report
  "line N is module-level code (not inside any definition)". Errors
  mirror `code_outline`: empty path, workspace escape, missing file,
  unsupported extension, out-of-range line ("Use code_outline to see
  the file's structure"), syntax errors reported as a warning with line
  numbers. Not registered in any registry.
- **Bug found & fixed during development**: the first version unwrapped
  `decorated_definition` *during* the parent walk, which ping-ponged
  forever between the wrapper and its inner node (infinite loop). Fixed
  by collecting the raw chain first, then unwrapping.
- **`tests/test_code_tools_symbol_at.py`** (new, 15 tests): class >
  method chain, private method, class-header line, standalone function,
  decorated function, module-level lines, out-of-range/zero/non-int
  line errors, `broken.py` syntax errors with line numbers, and the
  shared error patterns. All 15 pass.
- **Demo**: `investigations/code-tools-demo-symbol-at.md` — real output
  from `ralphman/scheduler.py` lines 1, 77, 125, 186, 265/266 (module
  level, class header, method body, nested local function) plus the
  out-of-range error.
- **Full suite** (`run_tests.py --python-only`): 1599 tests, one
  failure — `ralphman/tests/test_coordinator_scheduling` — which
  **passes when re-run in isolation** (10/10, PASS). Looks like a
  flaky/timing-sensitive test unrelated to this goal (this goal adds
  files only and touches nothing shared).

### Final verification (this iteration)

- Full suite re-run (`python run_tests.py --python-only`): **PASS** —
  1599 tests, 0 failures. The earlier `test_coordinator_scheduling`
  failure was confirmed flaky (passes in isolation and in the full
  re-run).
- `tests/test_code_tools_symbol_at`: PASS, 15 tests.
- File-size guardrail: PASS.
- Committed all new files.

Goal 35 is complete.

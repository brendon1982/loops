# Progress

## Goal 39: `code_wrap_node` tool — COMPLETE

### What was built

- `tools/code_wrap_node.py` (377 lines): exports `TOOL_NAME`,
  `TOOL_SPEC`, `code_wrap_node(...)`. Reuses `_resolve`, `_NODE_TYPES`,
  and `splice_range` from `code_edit_node` (no duplication).
  - `try_except`: wraps the node's body in `try:` / `except
    <clause>:` with default clause `Exception` and handler body
    `raise` (behavior-preserving). Re-indents the body one level from
    the block's own column, so nesting at any depth is preserved.
    Rejects one-line defs actionably.
  - `decorator`: inserts the decorator line above the `def` at the
    node's indentation; rejects stacking on already-decorated nodes
    and decorators not starting with `@`.
  - Validation: tree-sitter `parse_errors` PLUS `ast.parse` for `.py`
    files (tree-sitter's Python grammar is indentation-lenient); a
    broken file is never written.
  - Dry-run support via `dry_run` param and `default_dry_run`
    (codeToolsDryRunDefault setting).
  - Success output reports line ranges: "Wrapped 'X' body in
    try/except(Exception): was lines 8-10, now 8-13."
- `tools/code_edit_node.py`: additive refactor only (shared
  `offset_of_row`/`splice_range` helpers); its 21 tests pass
  unchanged.
- Fixture `tests/fixtures/code_tools/wrap_sample.py` (38 lines).
- `tests/test_code_tools_wrap_node.py` (238 lines, 20 tests):
  try_except default/custom clause, nested indentation
  (`Outer::Inner::deep`), decorator on method and standalone fn,
  class node_type rejection, already-decorated rejection, one-line
  def rejection, unresolved/ambiguous handle errors (goal 38
  patterns), dry-run modes, output line-range format, and
  `ast.parse` verification of the result in every success case.
- Demo: `investigations/code-tools-demo-wrap-node.md` — both
  transforms applied to a scratch copy of `tools/code_symbol_at.py`,
  before/after snippets included; result parses cleanly.

### Verification

- `python -m unittest tests.test_code_tools_wrap_node` — 20 tests OK.
- `python -m unittest tests.test_code_tools_edit_node` — 21 tests OK.
- Full suite `python run_tests.py` — VERDICT: PASS (131 modules,
  1674 tests, 0 failures).
- Tool is NOT registered in any registry (per goal constraint).

### Bugs fixed this goal (recorded for future reference)

1. First body line under-indented by one level: the first line of the
   body slice has no leading whitespace, so it needed the block's
   implicit column + 4, not the shared `body_indent`.
2. Tree-sitter does not report Python indentation errors; validation
   must be paired with stdlib `ast.parse` for `.py` files.
3. Post-transform line ranges must be recomputed by re-resolving the
   node on the new source.
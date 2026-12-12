# Goal: `code_wrap_node` tool — structural wrapping transforms

Build the `code_wrap_node` tool on top of the code-tools foundation
(goal 33). This goal adds new modules only; it changes no existing
behavior.

## What the tool does

`code_wrap_node(path, node_type, qualified_name, transform, ...)`
applies a structural transform to a syntactic unit identified by its
handle: wrap its body in a construct, or add a decorator. These are
mechanical operations that are painful with text editing and trivial
with node ranges.

The tool respects the `codeToolsDryRunDefault` setting (goal 42):
when true, the tool defaults to dry-run mode (reports what would
change without writing). The model can override per-call with a
`dry_run` parameter.

## Design requirements (optimized for a small model)

- Parameters:
  - `path` (string): file to edit.
  - `node_type` (string): `function` or `method` (v1 wraps
    definitions, not classes).
  - `qualified_name` (string): the `::`-joined handle chain.
  - `transform` (string, required): one of exactly two transforms:
    - `try_except` — wrap the node's body in a `try:` block with a
      configurable `except` clause. Optional parameter `except_clause`
      (string, default `Exception`): the exception type(s) to catch,
      e.g. `ValueError` or `(ValueError, TypeError)`.
    - `decorator` — add a decorator to the node. Required parameter
      `decorator` (string): the decorator expression, e.g.
      `@staticmethod` or `@cache`.
- Handle resolution: identical rules to `code_edit_node` (goal 38) —
  fresh read, ambiguity rejection, actionable not-found errors listing
  available handles.
- Validation before writing (same discipline as goal 38):
  - The transformed source must parse cleanly; if not, reject and
    report errors with line numbers. The file is NOT modified.
  - The transform must be applicable to the node (e.g. `decorator`
    on a method inside a class is fine; `try_except` on a node whose
    body is already a single `try` is allowed but noted).
- Indentation: the transform must re-indent the wrapped body
  correctly (Python is indentation-sensitive). This is the main
  implementation risk — test it hard.
- Output on success: confirm what changed —
  "Wrapped 'SchedulerService::run' body in try/except(Exception):
  was lines 23-40, now 25-44."
- Error behavior: every error message must include an actionable next
  step (same patterns as goals 37-38).

## Steps

1. Create `tools/code_wrap_node.py` exporting `TOOL_NAME`, `TOOL_SPEC`,
   and the implementation. Keep under 500 lines; share handle
   resolution and splice logic with `code_edit_node`'s modules where
   natural (import from them; do not duplicate).
2. Implement both transforms:
   - `try_except`: locate the body node(s), compute the new indented
     body, splice `try:` + indented body + `except <clause>:\n
     <handler body>` around it. Decide and document the default
     handler body (suggest: `raise` — re-raise, so the wrap is
     behavior-preserving unless the model edits the handler).
   - `decorator`: insert the decorator line above the `def`/`class`
     line at the correct indentation.
3. Write tests (`tests/test_code_tools_wrap_node.py`) with a new
   fixture `tests/fixtures/code_tools/wrap_sample.py`:
   - `try_except` on a function: body correctly indented, except
     clause present, file parses.
   - `try_except` with custom `except_clause`.
   - `decorator` on a method and on a standalone function.
   - Nested indentation preserved (function inside a class inside
     another class).
   - Invalid transform target (e.g. `decorator` on a class when the
     spec says function/method only) rejected actionably.
   - Unresolved/ambiguous handle errors match goal 38's patterns.
   - Resulting file parses cleanly in every success case.
4. Run the narrowest tests first, then the full suite
   (`run_tests.py`). All must pass.
5. Do NOT register the tool in any registry yet.
6. Write a short demo: apply each transform to a scratch copy of a
   repo file and save before/after to
   `investigations/code-tools-demo-wrap-node.md`.
7. Update `PROGRESS.md`, commit, and output
   `<promise>COMPLETE</promise>`.

## Constraints

- Additive only: do not modify any existing tool, registry entry, or
  shared utility. All existing tests must pass unchanged.
- Do not add entries to the file-size allowlist. Every new file under
  500 lines.
- Do not import `tree_sitter` directly; use the foundation's adapter.
- Exactly two transforms in v1 (`try_except`, `decorator`). No
  extract-function or other transforms.
- Python only for this goal.
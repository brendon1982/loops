# Goal: `code_edit_node` tool — replace a syntactic unit by handle

Build the `code_edit_node` tool on top of the code-tools foundation
(goal 33). This is the load-bearing editing tool: it replaces a
syntactic unit (a function, method, or class) identified by its handle,
not by exact text matching. This goal adds new modules only; it
changes no existing behavior.

## What the tool does

`code_edit_node(path, node_type, qualified_name, new_text)` resolves
the handle `(path, node_type, qualified_name)` to the node's byte
range in a freshly-read file, splices `new_text` in place of the node,
writes the file back as UTF-8, and invalidates the parser cache for
that path. Single-node edits only — no batch mode in v1.

The tool respects the `codeToolsDryRunDefault` setting (goal 42):
when true, the tool defaults to dry-run mode (reports what would
change without writing). The model can override per-call with a
`dry_run` parameter. The tool also respects
`codeEditNodeMaxReplacements` (goal 42) as a cap on lines in
`new_text`.

## Design requirements (optimized for a small model)

- Parameters:
  - `path` (string): file to edit.
  - `node_type` (string): `class`, `function`, or `method`.
  - `qualified_name` (string): the `::`-joined chain, e.g.
    `SchedulerService::run` or `standalone`.
  - `new_text` (string): the replacement source for the whole node
    (including its `def`/`class` line — the replacement replaces the
    entire node, not just its body).
- Handle resolution rules (from the foundation, goal 33):
  - Resolve against a freshly-read file at call time.
  - Duplicate handle in one scope: reject with an explicit ambiguity
    error listing the conflicting locations. Never guess.
  - Unresolved handle: error listing the handles that DO exist in the
    file, so the caller can self-correct.
- Validation before writing (all must pass or nothing is written):
  - The resolved node's type matches `node_type`.
  - `new_text` parses as valid Python at the splice point (parse the
    resulting source; if it has syntax errors, reject and report them
    with line numbers — do NOT write a broken file).
  - The file is UTF-8 decodable.
- After a successful write: invalidate the cache for that path so the
  next tool call re-parses.
- Error behavior (every error message must include an actionable next
  step):
  - Ambiguity: "Handle 'X' matches 2 definitions (lines 10 and 45).
    Use code_outline to inspect, or rename one first."
  - Not found: "No 'function X' in this file. Found: ... (list). Use
    code_outline to see the file's structure."
  - Type mismatch: "Handle 'X' is a class, not a function. Use
    node_type='class'."
  - New text invalid: "Replacement text has syntax errors near line
    N. The file was NOT modified."
- Output on success: confirm what changed —
  "Replaced 'SchedulerService::run' (was lines 23-40, 18 lines) with
  15 lines. File now has N lines."

## Steps

1. Create `tools/code_edit_node.py` exporting `TOOL_NAME`, `TOOL_SPEC`,
   and the implementation. Keep under 500 lines; share splice logic
   via `tools/code/` modules.
2. Implement: read file bytes (UTF-8) → parse → resolve handle →
   validate node type → build new source (bytes before node +
   new_text + bytes after node) → parse the new source to validate →
   write → invalidate cache.
3. Write tests (`tests/test_code_tools_edit_node.py`) with a new
   fixture `tests/fixtures/code_tools/edit_sample.py`:
   - Replace a method's body: file changes correctly, cache
     invalidated (next parse reflects the edit).
   - Replace a whole class.
   - Duplicate handle rejected with ambiguity error.
   - Unresolved handle error lists available handles.
   - Type mismatch error is actionable.
   - Invalid replacement text: file NOT modified, errors reported.
   - Non-ASCII content in the file round-trips correctly after edit.
   - Sequential edits: edit, then edit again using a handle resolved
     after the first edit (proves handles survive intervening edits).
4. Run the narrowest tests first, then the full suite
   (`run_tests.py`). All must pass.
5. Do NOT register the tool in any registry yet.
6. Write a short demo: use the tool's implementation to make a real
   (then reverted) edit to a scratch copy of a repo file, and save the
   before/after to `investigations/code-tools-demo-edit-node.md`.
7. Update `PROGRESS.md`, commit, and output
   `<promise>COMPLETE</promise>`.

## Constraints

- Additive only: do not modify any existing tool, registry entry, or
  shared utility. All existing tests must pass unchanged.
- Do not add entries to the file-size allowlist. Every new file under
  500 lines.
- Do not import `tree_sitter` directly; use the foundation's adapter.
- Single-node edits only. No batch mode.
- Python only for this goal.
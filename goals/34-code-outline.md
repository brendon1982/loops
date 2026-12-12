# Goal: `code_outline` tool — structural map of a source file

Build the `code_outline` tool on top of the code-tools foundation
(goal 33). This goal adds new modules only; it changes no existing
behavior.

## What the tool does

`code_outline(path)` returns a compact structural map of a Python
file: every class, function, and method with its qualified name,
kind, and 1-based inclusive line range. This is the "table of
contents" the agent uses instead of reading whole files.

## Design requirements (optimized for a small model)

- Parameters: `path` only. No language parameter — the language is
  auto-detected from the file extension via the foundation's
  `language_for_path()`.
- Output format: one line per definition, compact and predictable:
  `KIND qualified_name (start-end)`, e.g.
  `class SchedulerService (10-85)`,
  `method SchedulerService::run (23-40)`,
  `function standalone (90-95)`.
  No signatures, no docstrings, no body text — token economy is the
  point.
- Performance budget: outlining a 500-line file must complete in
  under 50 ms and produce under 30 lines of output.
- Settings: respects `codeOutlineMaxEntries` (goal 42) as the cap on
  definitions returned. Also respects `codeToolsMaxFileSize` (goal 42)
  — files above the threshold are not parsed.
- Error behavior (every error message must include an actionable next
  step):
  - Unsupported extension: "Unsupported file type '.xyz'. code_outline
    supports: .py. Use read_file for other file types."
  - File has syntax errors: report the parse errors with line numbers
    (via the foundation's `parse_errors` helper) and still return the
    outline of whatever parsed successfully, prefixed with a warning.
  - File not found: standard not-found message.

## Steps

1. Create `tools/code_outline.py` exporting `TOOL_NAME`, `TOOL_SPEC`
   (same dict shape as `tools/read_file.py`'s spec), and the
   implementation function. Keep it under 500 lines; split into
   `tools/code/` helper modules if needed.
2. Implement using the foundation: `get_tree(path)` from the cache,
   walk the tree collecting definition nodes per the language
   registry's definition-node list, build qualified names by walking
   up parents.
3. Write tests (`tests/test_code_tools_outline.py`) using the
   committed fixtures from goal 33 (`tests/fixtures/code_tools/`):
   - `sample.py` produces exactly the expected outline entries with
     correct line ranges.
   - `broken.py` returns a partial outline plus a syntax-error
     warning.
   - Unknown extension produces the actionable error message.
   - Performance: outlining a generated ~500-line file stays under
     the budget (assert on output line count; timing assertion is
     optional but welcome).
4. Run the narrowest tests first, then the full suite
   (`run_tests.py`). All must pass.
5. Do NOT register the tool in any registry yet (registration is a
   separate later goal). The tool module exists and is tested, but is
   not wired into `tools/core/registry_names.py` or dispatch.
6. Write a short demo: run the tool's implementation function against
   two real repo files (e.g. `ralphman/scheduler.py` and a test file)
   and save the output to `investigations/code-tools-demo-outline.md`
   with a one-paragraph note on output quality.
7. Update `PROGRESS.md`, commit, and output
   `<promise>COMPLETE</promise>`.

## Constraints

- Additive only: do not modify any existing tool, registry entry, or
  shared utility. All existing tests must pass unchanged.
- Do not add entries to the file-size allowlist. Every new file under
  500 lines.
- Do not import `tree_sitter` directly; use the foundation's adapter.
- Python only for this goal (the language registry already restricts
  to `.py`).
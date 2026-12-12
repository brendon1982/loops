# Progress

## Goal 38: `code_edit_node` tool — COMPLETE (this iteration)

Built `tools/code_edit_node.py` (306 lines) on top of the code-tools
foundation (goal 33). Additive only; no existing tool, registry, or
shared utility was modified.

### What was added

- `tools/code_edit_node.py` — exports `TOOL_NAME`, `TOOL_SPEC`, and
  `code_edit_node(path, node_type, qualified_name, new_text, workspace,
  dry_run=None, default_dry_run=False, max_replacement_lines=None,
  default_max_replacement_lines=50)`.
  - Resolves the handle against a freshly-read file (own resolver over
    `tools.code.defs` helpers; `node_type` is the friendly label
    `class`/`function`/`method`, where `method` requires a `::`
    qualifier).
  - Splices `new_text` over the whole node's byte range (preserving the
    trailing newline), re-parses the spliced source, and only writes
    when validation passes; invalidates the parser cache after write.
  - Dry-run mode via `dry_run` param or `default_dry_run` (flows from
    the `codeToolsDryRunDefault` setting, goal 42 — not yet wired).
  - Line cap on `new_text` via `max_replacement_lines` /
    `default_max_replacement_lines` (flows from
    `codeEditNodeMaxReplacements`, goal 42 — not yet wired).
  - Actionable errors: ambiguity lists conflicting lines; not-found
    lists available handles; syntax errors report line numbers and
    confirm the file was NOT modified; non-UTF-8 files rejected.
- `tests/fixtures/code_tools/edit_sample.py` — fixture with a class,
  two methods, a standalone function, a decorated function, and
  non-ASCII content.
- `tests/test_code_tools_edit_node.py` — 21 tests: method replacement
  + cache invalidation, whole-class replacement, standalone function,
  ambiguity rejection, unresolved-handle listing, type mismatch,
  method-requires-qualifier, invalid node_type, syntax-error no-write,
  line cap (default + custom), dry-run (explicit, default-setting,
  override), non-ASCII round-trip, sequential edits (handles survive
  intervening edits), path errors.
- `investigations/code-tools-demo-edit-node.md` — demo: dry-run
  preview + real edit of `_search_file` in a scratch copy of
  `tools/code_find_def.py`, then reverted.

### Verification

- `python -m unittest tests.test_code_tools_edit_node` — 21/21 OK.
- Full suite via `run_tests.py` — 130 modules, 1654 tests, 0 failures;
  js 18 files, 0 failed. VERDICT: PASS.
- File-size guardrail: all new files well under 500 lines; no
  allowlist entries added.
- Tool NOT registered in any registry (per goal constraint).

### Notes for later goals

- Goal 41 (registration) will wire `default_dry_run` and
  `default_max_replacement_lines` from the settings system.
- Goal 39 (`code_wrap_node`) can reuse the `_splice` pattern; it
  currently lives privately in `code_edit_node.py`.
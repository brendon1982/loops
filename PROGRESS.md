# Progress

## Goal: Read-only Tree-sitter code tools for the review registry — DONE

- `tools/review_registry.py`: `TOOLS` is now `[run_command, read_file,
  search_file] + READONLY_CODE_TOOL_SPECS` (code_outline, code_symbol_at,
  code_find_def, code_find_node). `write_file`/`edit_file` removed;
  `code_edit_node`/`code_wrap_node` excluded. Module docstring updated.
- `tools/core/registry_names.py`: added `READONLY_CODE_TOOL_SPECS` (the
  four read tools); updated the `CODE_TOOL_SPECS` comment so the boundary
  is explicit (write tools stay excluded from review/consolidation).
- `tools/core/__init__.py`: re-exports `READONLY_CODE_TOOL_SPECS`.
- `tools/consolidation_registry.py`: inherits the change via
  `REVIEW_TOOLS` (confirmed intended); docstring/comment updated.
- Dispatch/metadata routing in `tools/core/` needed no changes (the
  `code_*` branches are registry-agnostic; `registered` gating keeps
  unregistered tools unknown). `tools/intent/signature.py` needs no
  changes: code tools fall through to the canonical-args hash in
  `operation_key` (same as the loop registries already do).
- Tests in `tools/test_tools_registries.py`: exact tool-name set for
  review (read-only set), exact set for consolidation (review +
  propose_goal), write tools unknown in review registry, and a dispatch
  smoke test running all four read-only code tools through the review
  registry's `execute_tool`.

## Verification

- `python -m unittest tools.test_tools_registries` — 14 tests OK.
- `python run_tests.py --python-only` — full suite PASS (156 modules,
  1986 tests, 0 failures).

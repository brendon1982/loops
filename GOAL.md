# Read-only Tree-sitter code tools for the review registry

Rework the review agent's tool set in `tools/review_registry.py`:

1. Remove `write_file` and `edit_file` from `TOOLS` — reviewers no longer
   modify the workspace (their state channel becomes the progress record,
   added in a sibling goal; `run_command` stays, so workspace mutation is
   still technically possible via shell — that is accepted for now).
2. Add the read-only Tree-sitter code tools: `code_outline`,
   `code_symbol_at`, `code_find_def`, `code_find_node`. Do NOT add
   `code_edit_node` or `code_wrap_node` (they write).

## Implementation notes

- `tools/core/registry_names.py` currently documents `CODE_TOOL_SPECS` as
  loop-registry-only ("the chat, review, and consolidation registries must
  never see them"). Update that comment and introduce a
  `READONLY_CODE_TOOL_SPECS` list (the four read tools) so the boundary is
  explicit and the write tools stay excluded.
- Dispatch/metadata routing in `tools/core/` already handles the code tools
  (they are registered in the loop registries); verify the review registry
  can reuse the same dispatch branches without changes, and that
  `tools/intent.py` operation signatures stay in sync.
- `consolidation_registry` builds on `review_registry.TOOLS`, so it
  inherits the change automatically — confirm that is intended (it is:
  consolidation also should not write workspace files).
- Update the `review_registry` module docstring (it currently says "the
  four core tools").

## Tests

Registry composition tests (exact tool-name sets for review and
consolidation), and a dispatch smoke test that each newly added code tool
executes through the review registry's `execute_tool`. Run the full suite
before completing.

## Dependencies

None — independent of the other goals.
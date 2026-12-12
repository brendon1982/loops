# Progress — Goal 12: tool-usage guidance in review pipeline prompts

## Done

1. **Shared guidance constant** — `ralphman/settings/defaults.py` now
   defines `REVIEW_TOOL_GUIDANCE`: the tool-usage guidance text
   (prefer `search_file` with context lines over grep/sed chains;
   Tree-sitter tools `code_outline` / `code_find_def` / `code_find_node`
   / `code_symbol_at` / `code_edit_node`; commit to one hypothesis per
   search — 2-3 searches then read the region; read whole regions, not
   fragments). Text mirrors the chat prompt's guidance (goal 11) so the
   two stay consistent.
2. **Default review step prompts** — `DEFAULTS["reviewPipeline"]`
   architecture and code steps now append `REVIEW_TOOL_GUIDANCE` to
   their role-specific text (appended, not substituted).
3. **Live settings file** — `ralphman/data/settings.json`
   `reviewPipeline` copies updated to the new default prompts
   (verified byte-identical to `defaults.py` per step). Note:
   `ralphman/data/` is gitignored, so this change is not committed.
4. **Consolidation prompt decision (explicit)** — `_CONSOLIDATION_PROMPT`
   in `ralphman/coordinator/pipeline.py` deliberately gets **no** tool
   guidance: the consolidation agent reads the progress record and
   calls `propose_goal`; it never edits code. The decision is recorded
   as a comment in `_run_consolidation`.
5. **Single-source decision** — the settings.json copies are kept as
   byte-identical copies of the defaults (the settings file is the live
   override layer; goal 10's pattern for `chatSystemPrompt` was an
   alias because that key is a single string). The duplication is
   documented in the `REVIEW_TOOL_GUIDANCE` comment as a known sync
   burden.
6. **Tests** — `test_settings_defaults.py` gains
   `test_review_pipeline_defaults_carry_tool_guidance`: every default
   step's prompt ends with `REVIEW_TOOL_GUIDANCE`, names all five
   code tools plus `search_file` / "2-3 searches" / "whole region",
   and keeps its role text ("architecture reviewer" / "code reviewer").

## Verification

- `python run_tests.py --python-only ralphman`: PASS — 102 modules,
  1041 tests, 0 failures (includes `test_settings_parity`
  ChannelParityTest, `test_settings_defaults`, `test_settings_validation`,
  `test_settings_args`, `test_coordinator_rollup`,
  `test_coordinator_recovery`).
- settings.json ↔ defaults.py prompt parity checked with a script.

## Notes

- `ralphman/tests/test_server_shutdown.py` fails to import
  (`server_helpers` not on sys.path) when run standalone — pre-existing,
  reproduces on a clean stash; the parallel runner discovers it fine.
# PROGRESS

## Goal: Split tools/core.py — COMPLETE

`tools/core.py` (827 lines) was split into the `tools/core/` package.
Pure refactor: no behavior or API changes; `from tools.core import ...`
keeps working via re-exports in `tools/core/__init__.py`.

### New modules (all under 500 lines)

- `tools/core/__init__.py` (90) — package docstring (design notes moved
  from the old module docstring) + re-exports of every public name.
- `tools/core/outcome.py` (23) — the `ToolOutcome` dataclass.
- `tools/core/registry_names.py` (100) — spec aliases
  (`CORE_TOOL_SPECS`, `PROGRESS_UPDATE_TOOL_SPEC`,
  `CHAT_RENAME_TOOL_SPEC`) and tool-name sets (`BOARD_TOOLS`,
  `FEATURE_TOOLS`, `GOAL_CARD_TOOLS`, `FEATURE_CARD_TOOLS`).
- `tools/core/board_dispatch.py` (171) — `_BOARD_CORE_DISPATCH`,
  `_FEATURE_DISPATCH`, `_board_dispatch_with_limits`, `_board_label`,
  `_feature_label`.
- `tools/core/dispatch.py` (423) — `make_execute_tool()`.
- `tools/core/metadata.py` (103) — `make_tool_metadata()`.

### Other changes

- Deleted `tools/core.py`.
- `tools/intent.py`: updated two doc comments pointing at
  `tools/core.py::GOAL_CARD_TOOLS` / `::FEATURE_CARD_TOOLS` to
  `tools/core/registry_names.py::...`.
- Dropped dead code that had no references anywhere: the unused
  `_resolve_workspace_path()` helper and unused spec re-exports
  (`PROPOSE_GOAL_SPEC`, `GOAL_CORE_TOOL_SPECS`,
  `BOARD_INSIGHT_TOOL_SPECS`, `GOAL_LINK_TOOL_SPECS`,
  `GOAL_COMMENT_TOOL_SPECS`, `BOARD_QUERY_TOOL_SPECS`,
  `BOARD_SEARCH_TOOL_SPECS`, `GOAL_TAG_TOOL_SPECS`,
  `GOAL_WATCH_TOOL_SPECS`, `FEATURE_TOOL_SPECS`,
  `FEATURE_PIPELINE_TOOL_SPECS`, `FEATURE_WATCH_TOOL_SPECS`).
  Registries import these specs directly from their own modules.
- Docstring references to `tools/core.py` in other tool modules left
  unchanged (still accurate: the package lives at `tools/core/`).

### Verification

- `python -m unittest discover -s tools -t . -p "test_*.py"`: 547 tests, OK.
- `python run_tests.py`: VERDICT PASS — 86 modules, 1524 tests, 0 failures.
- No module in `tools/core/` exceeds 500 lines (max: dispatch.py, 423).

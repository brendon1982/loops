# Progress

## Goal: Split tools/goal_tools.py — COMPLETE

- Read `tools/goal_tools.py` (745 lines) and inventoried its contents:
  constants, six TOOL_SPECs, goal-db helpers, formatting helpers, and
  the six tool implementations.
- Split into three modules (following the `tools/core/` re-export
  convention):
  - `tools/goal_specs.py` (289 lines) — constants + TOOL_SPECs +
    `GOAL_CORE_TOOL_SPECS`.
  - `tools/goal_support.py` (186 lines) — goal-db helpers
    (`read_goal_text`, `write_goal_text`) and formatting helpers
    (`_fmt_time`, `_fmt_goal_line`, `_fmt_goal_record`, `_fmt_history_rows`,
    `_fmt_link_rows`, `_fmt_comment_rows`, `_fmt_blocked_by`, `_error`,
    `_positive_int`).
  - `tools/goal_tools.py` (328 lines) — the six tool implementations
    (`goal_list`, `goal_read`, `goal_create`, `goal_update`,
    `goal_delete`, `goal_move`, `_resolve_goal`) plus re-exports of all
    names from the two new modules, so every existing
    `from tools.goal_tools import ...` keeps working unchanged.
- No importers needed changes (`tools/core/board_dispatch.py`,
  `tools/chat_registry.py`, `tools/board_insight.py`,
  `tools/board_search.py`, and the tests all import from
  `tools.goal_tools`, which re-exports everything).
- Removed `tools/goal_tools.py` from the ALLOWLIST in
  `tests/test_file_size_guardrail.py`.
- Verified: `python -m unittest discover -s tools` (547 tests OK),
  `python -m unittest discover -s tests` (38 tests OK). No module
  exceeds 500 lines.
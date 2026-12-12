# Progress

## Goal: Split tools/board_insight.py and tools/intent.py — COMPLETE

Both oversized tool modules have been split into packages following the
`tools/core/` convention (sibling modules + re-exporting `__init__.py`).

### tools/board_insight/ (was 528 lines)
- `__init__.py` (68) — package docstring + re-exports of the public names
  (`board_history`, `goal_events`, `board_stats`, `TOOL_SPEC_*`,
  `BOARD_INSIGHT_TOOL_SPECS`).
- `specs.py` (122) — the three TOOL_SPEC dicts.
- `support.py` (64) — read-only connection helpers, argument validators,
  shared constants.
- `history.py` (100) — `board_history`.
- `events.py` (121) — `goal_events` (+ `_fmt_payload`).
- `stats.py` (115) — `board_stats`.

### tools/intent/ (was 525 lines)
- `__init__.py` (75) — package docstring + re-exports (`intent_signature`,
  `operation_key`, `shell_intent`, `board_intent`, `feature_intent`,
  `canonical_json`, `GOAL_CARD_TOOLS`, `FEATURE_CARD_TOOLS`).
- `shell.py` (331) — shell command parsing/classification.
- `cards.py` (79) — board/feature tool signatures.
- `signature.py` (85) — `intent_signature`, `canonical_json`,
  `operation_key`.

### Import updates
- `tools/feature_pipeline_tools.py`: `_fmt_payload` now imported from
  `tools.board_insight.events`.
- All other importers (`tools/chat_registry.py`, `tools/core/board_dispatch.py`,
  `shared/duplicates.py`, `ralph/duplicates.py`, tests) keep working
  unchanged via the package re-exports.

### Guardrail
- Removed `tools/board_insight.py` and `tools/intent.py` from ALLOWLIST in
  `tests/test_file_size_guardrail.py`.

### Verification
- `tools.test_intent` + `tools.test_board_insight`: 80 tests OK.
- Full `tools/` suite: 547 tests OK.
- `tests/` suite: 38 tests OK.
- Repo-wide discovery: 694 tests, only 2 failures in
  `test_run_tests_parallel.py` — verified pre-existing on a clean tree
  (git stash), unrelated to this refactor.
- No new module exceeds 500 lines (largest: `tools/intent/shell.py`, 331).

Pure refactor: no behavior or API changes.

## State

Done and committed locally (commit 3988ca6, "Split tools/board_insight.py
and tools/intent.py into packages"). No next step remains for this goal.

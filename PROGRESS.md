# Progress

## Goal 52: Bound `search_file` output with a byte budget

### Done this iteration

- **`tools/search_file.py`**: added a total byte budget.
  - New `DEFAULT_MAX_BYTES = 8000` module constant and `MARKER_RESERVE = 128`
    (reserved so sections + truncation marker never exceed the budget).
  - New parameters: `max_bytes` (explicit override) and `default_max_bytes`
    (the `max_output` setting, threaded in by core.py). Precedence:
    `max_bytes` > `default_max_bytes` > `DEFAULT_MAX_BYTES`.
  - Main loop tracks accumulated section bytes; when the next section would
    exceed the budget it stops and appends a marker reporting true totals:
    `... [output truncated at N bytes; M more matches in K files not shown]`.
    If even the first section exceeds the budget, the result is only the
    marker. True totals are computed by `_count_matches_in_file()` over the
    unprocessed candidates.
  - Tool spec description updated to mention the byte budget. Required
    parameters unchanged.
- **`tools/core.py`**: `search_file` dispatch now passes
  `default_max_bytes=max_output` (mirrors `read_file`; no extra ceiling).
- **`tools/test_search_file.py`**: 8 new tests (23 total, all pass):
  budget truncation with true totals, first-section-exceeds-budget case,
  under-budget result unchanged, explicit `max_bytes` override, module
  default when no setting supplied, larger `default_max_bytes` raises the
  budget with no ceiling, explicit arg wins over default, `max_bytes=0`
  rejected.
- **`tools/test_tools.py`**: added two dispatch tests — tiny `max_output`
  truncates search results, large `max_output` is not capped.

### Current state

- Fixed the two dispatch-test errors: `RegistryTests.execute()` in
  `tools/test_tools.py` now accepts a `max_output` keyword argument
  (default 8000) and forwards it to `execute_tool`.
- `python -m unittest tools.test_tools` → 60 tests OK.
- `python run_tests.py` → **12/12 test files passed** (full suite green).

### Next step

- Goal 52 is complete; commit.
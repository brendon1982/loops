# Goal 03: Use injected limits to make the board limit tests fast

## Status: COMPLETE

## Changes (tests only — no production behaviour changes)

### tools/test_board_query.py
- `BoardQueryLimitTests.test_default_limit_truncates_with_marker`: no
  longer seeds `MAX_QUERY_LIMIT + 10` (510) cards. Now seeds 6 cards and
  dispatches through `execute_tool` with `query_limit=5`, asserting the
  truncation marker, the exact row count (5 rows + header + marker = 7
  lines), and a cheap change-detector `assertEqual(DEFAULT_QUERY_LIMIT,
  100)` (imported from `tools.board_query`).
- `test_explicit_limit_truncates_with_marker`,
  `test_limit_is_capped_at_maximum`,
  `test_no_truncation_marker_when_under_limit`: unchanged (already seed
  only 3–5 cards and call `board_query` directly — fast).
- `BoardQueryInjectedLimitTests.test_injected_default_above_maximum_is_clamped`:
  was also seeding 510 cards (same ~20s cost). Now seeds 6 cards with
  `query_limit=99999` and asserts the header shows the clamped
  `limit=500` with no truncation — the clamp is fully observable in the
  effective-limit header without seeding 500+ cards.

### tools/test_board_search.py
- `BoardSearchLimitTests` already seeded only 3–5 cards, so its three
  tests were left alone. Added a cheap change-detector
  `test_default_limit_constant_is_pinned` asserting
  `DEFAULT_SEARCH_LIMIT == 20`.
- `BoardSearchInjectedLimitTests.test_injected_default_above_maximum_is_clamped`:
  was seeding `MAX_SEARCH_LIMIT + 10` (110) cards; now seeds 6 cards
  with `search_limit=99999` and asserts the clamped `limit=100` header.

## Timings (Windows, `python -m unittest`, before → after)

- `tools.test_board_query.BoardQueryLimitTests`: **21.5s → ~0.3s**
  (baseline measured twice: 21.56s / 21.47s).
- All four limit-related classes (query + search, limit + injected):
  18 tests in **4.1s** after the change (the remaining time is the
  unavoidable per-card goal-db creation in the other small tests).
- Full `tools.test_board_query tools.test_board_search`: 60 tests in
  **7.0s**, all passing.

## Acceptance criteria

- [x] No limit test seeds more than ~10 cards (max is now 6);
      truncation/clamping fully asserted via injected limits.
- [x] `DEFAULT_QUERY_LIMIT == 100` and `DEFAULT_SEARCH_LIMIT == 20`
      pinned by cheap change-detector assertions.
- [x] `python -m unittest tools.test_board_query tools.test_board_search`
      passes; the previously slow class runs in well under 5 seconds.
- [x] No production behaviour changes (only test files touched).
# Goal 03: Use injected limits to make the board limit tests fast

`tools/test_board_query.py::BoardQueryLimitTests` seeds
`MAX_QUERY_LIMIT + 10` (510) cards through `BoardStore.create_card`,
and each card creation eagerly creates and migrates a whole per-goal
SQLite database file. The class takes ~22 seconds, almost all of it in
`test_default_limit_truncates_with_marker`. Goal 01 added injected
limits (`query_limit` / `search_limit` on `make_execute_tool`,
`default_limit` on the tool functions); use them here.

Depends on goal 01.

## What to build

1. **`tools/test_board_query.py::BoardQueryLimitTests`**:
   - `test_default_limit_truncates_with_marker`: seed just over the
     *default* limit (e.g. 105 cards is still slow — prefer dispatching
     through `execute_tool` with `query_limit=5` and seeding ~6 cards,
     asserting the truncation marker and exact row count with the
     injected default). Keep one cheap assertion that the shipped
     default constant is what production uses:
     `assertEqual(DEFAULT_QUERY_LIMIT, 100)` (import it from
     `tools.board_query`) — a change-detector, not a behaviour test.
   - `test_explicit_limit_truncates_with_marker`,
     `test_limit_is_capped_at_maximum`,
     `test_no_truncation_marker_when_under_limit`: keep seeding small
     counts (3-5 cards) but dispatch through `execute_tool` with an
     injected `query_limit` where the test needs a different default;
     the explicit-`limit`-argument tests can stay as they are if they
     are already fast.
   - The goal is: no test in this class seeds more than ~10 cards.

2. **`tools/test_board_search.py`**: apply the same treatment to any
   limit test that seeds heavily (check `BoardSearchLimitTests`; if it
   already seeds only 3-5 cards, leave it alone and say so in
   PROGRESS.md).

3. **Verify the speedup**: time the affected test classes before and
   after (e.g. `python -m unittest tools.test_board_query.BoardQueryLimitTests -v`
   with timing) and record the numbers in PROGRESS.md.

## Acceptance criteria

- [ ] No limit test seeds more than ~10 cards; the truncation/clamping
      behaviour is still fully asserted via injected limits.
- [ ] A cheap assertion pins `DEFAULT_QUERY_LIMIT == 100` (and the
      search equivalent if applicable).
- [ ] `python -m unittest tools.test_board_query tools.test_board_search`
      passes, and the previously slow class runs in well under 5
      seconds (record before/after timings in PROGRESS.md).
- [ ] No production behaviour changes (this goal only touches tests).

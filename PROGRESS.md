# Progress

## Iteration: board tools — insight (history, events, stats) (GOAL.md)

### Done this iteration

- **`tools/board_insight.py`** (new): the three read-only insight board
  tools as pure functions returning result strings, plus their
  `TOOL_SPEC`s (`BOARD_INSIGHT_TOOL_SPECS`):
  - `board_history` — per-card history oldest-first, or board-wide
    newest-first with `limit`/`offset` paging (defaults 50, max 200).
    Card ids resolved to titles via `store.list_cards()`; deleted cards
    render as `(card deleted)` so the log stays readable.
  - `board_events` — the card's `events` table read straight from its
    goal database (SQLite source of truth; no filesystem archive).
    Filters: `iteration`, `kind`, `after` (seq high-water mark),
    `limit` (default 100, max 500). Payloads rendered as compact JSON
    when valid, raw text otherwise, truncated at 400 chars with an
    explicit marker.
  - `board_stats` — per-column counts, completion vs failure rate over
    finished cards, median/mean iteration count per done card (from the
    per-card `iterations` tables), oldest backlog item age in days, and
    started/finished counts (all time, or within a `since_days` window).
  - Read-only enforcement: the board catalogue and every goal database
    are opened via `sqlite3.connect("file:...?mode=ro", uri=True)`, so
    writes fail at the connection level. All errors are `error: ...`
    strings; no exception escapes a tool. Stdlib only.
- **`tools/core.py`**: added `board_history` / `board_events` /
  `board_stats` branches to `_BOARD_CORE_DISPATCH` (they route through
  the existing store-resolution branch, so a broken store degrades to
  an `error: ...` result). Labels already worked via `_board_label`
  (`board_history <card_id>`, `board_stats`).
- **`tools/chat_registry.py`**: `TOOLS` now appends
  `BOARD_INSIGHT_TOOL_SPECS` (chat-only; loop registry untouched).
- **`tools/test_tools.py`**: updated the two registered-tools name
  lists to include the three new tools.
- **`tools/test_board_insight.py`** (new): 27 tests covering per-card
  vs board-wide history (order, paging, bounds), deleted-card history
  readability, event filtering (iteration/kind/after/limit/combined,
  JSON vs raw payload, missing goal db), stats correctness against a
  seeded fixture board (including the empty-board case and the
  `since_days` window), read-only enforcement (byte-level DB snapshots
  unchanged; no WAL/SHM sidecars created), registry dispatch, broken
  store degradation, and loop-registry invisibility.

### Final state (verified)

- `python -m unittest tools.test_board_insight` → 27 tests OK.
- `python -m unittest discover -s tools -t .` → 159 tests OK.
- `python run_tests.py --python-only` → all suites PASS (329 tests:
  tests, feeder, tools, ralphman).

### Next step

None — the goal is complete. Commit and finish.

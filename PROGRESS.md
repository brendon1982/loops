# Progress

## Goal 01: Inject board tool limits through the tool dispatch — COMPLETE

### Changes

- `tools/board_query.py`: `board_query()` gained a `default_limit: int = None`
  keyword; when `None` the shipped `DEFAULT_QUERY_LIMIT` (100) is used,
  otherwise it replaces the default. The `MAX_QUERY_LIMIT` clamp still
  applies via `_bounded_int`. Docstring updated.
- `tools/board_search.py`: same treatment — `default_limit: int = None`
  on `board_search()`, defaulting to `DEFAULT_SEARCH_LIMIT` (20) when
  `None`, clamped by `MAX_SEARCH_LIMIT`. Docstring updated.
- `tools/core.py`:
  - `make_execute_tool`'s `execute_tool` closure gained `query_limit: int = None`
    and `search_limit: int = None` keyword parameters (documented like the
    existing knobs; `None` keeps the module hard-coded values).
  - The `board_query` / `board_search` entries in `_BOARD_CORE_DISPATCH`
    now accept a `default_limit` keyword and forward it to the tool.
  - New helper `_board_dispatch_with_limits(name, query_limit, search_limit)`
    binds the injected limits (clamped to `MAX_QUERY_LIMIT` /
    `MAX_SEARCH_LIMIT` at injection time so an oversized injected default
    is still clamped) and is used in the board dispatch branch.
- Tests (appended, no restructuring):
  - `tools/test_board_query.py`: `BoardQueryInjectedLimitTests` — injection
    truncates at 2 rows, no-injection keeps the shipped default, injected
    default above `MAX_QUERY_LIMIT` is clamped, explicit `limit` still
    overrides the injected default, and the `default_limit` keyword works
    on the tool function directly.
  - `tools/test_board_search.py`: `BoardSearchInjectedLimitTests` — same
    coverage for search.

### Verification

- `python -m unittest tools.test_board_query tools.test_board_search` — OK (59 tests).
- `python -m unittest discover -s tools -t .` — OK (349 tests).
- No changes to `ralphman/settings.py`, the settings UI, or the chat engine.
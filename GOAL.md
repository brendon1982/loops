# Goal 01: Inject board tool limits through the tool dispatch

Make the row limits of the two board query tools configurable via
injected keyword arguments, following the exact pattern the core tools
already use (`max_write_size`, `max_hunks`, `poll_interval`, ...).

## Context

- `tools/board_query.py` has module constants `DEFAULT_QUERY_LIMIT = 100`
  and `MAX_QUERY_LIMIT = 500`; `tools/board_search.py` has
  `DEFAULT_SEARCH_LIMIT = 20` and `MAX_SEARCH_LIMIT = 100`.
- `tools/core.py::make_execute_tool` already accepts configured knobs as
  keyword arguments (each defaulting to the module constant) and forwards
  them to the tool functions. The board dispatch table
  (`_BOARD_CORE_DISPATCH`) currently forwards only the caller's
  `limit` argument.
- This goal is plumbing only. Do NOT touch the settings file, the
  settings menu, or the chat engine — that is goal 02. Do NOT change
  any test files — that is goal 03.

## What to build

1. **`tools/board_query.py`**: add a `default_limit: int = None` keyword
   parameter to `board_query()`. When `None`, the existing
   `DEFAULT_QUERY_LIMIT` is used; when set, it replaces the default (the
   `MAX_QUERY_LIMIT` clamp still applies via `_bounded_int`). Update the
   docstring.

2. **`tools/board_search.py`**: same treatment — add
   `default_limit: int = None` to `board_search()`, defaulting to
   `DEFAULT_SEARCH_LIMIT` when `None`.

3. **`tools/core.py`**: add `query_limit: int = None` and
   `search_limit: int = None` keyword parameters to the closure returned
   by `make_execute_tool` (documented like the existing knobs: each
   defaults to the value the tool module hard-codes, so direct callers
   and tests are unaffected). Forward them in the `board_query` and
   `board_search` dispatch branches as `default_limit=query_limit` /
   `default_limit=search_limit`.

4. **Tests for the new plumbing** (new test cases, e.g. appended to
   `tools/test_board_query.py` and `tools/test_board_search.py`, or a
   small new test module — your choice, but do not restructure existing
   tests):
   - Calling through `execute_tool(...)` (the `make_execute_tool`
     closure) with `query_limit=2` / `search_limit=2` truncates at 2
     rows/cards even though the default is 100/20.
   - Calling without the kwarg still uses the shipped default.
   - An injected default above `MAX_QUERY_LIMIT` is still clamped.

## Acceptance criteria

- [ ] `board_query` and `board_search` accept `default_limit` and honour
      it; behaviour is unchanged when it is not passed.
- [ ] `make_execute_tool` accepts `query_limit` / `search_limit` and
      forwards them; all existing tests still pass.
- [ ] New tests cover injection, the unchanged default, and clamping.
- [ ] `python -m unittest discover -s tools -t .` passes (or the
      project's usual test command for the tools suite).
- [ ] No changes to `ralphman/settings.py`, the settings UI, or the
      chat engine.

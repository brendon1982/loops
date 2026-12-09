# Goal: Board tools foundation — path resolution, registry wiring, intent signatures

Add the plumbing that lets new tool modules talk to the Kanban board
databases and be dispatched as first-class tool calls. No new tools are
added by this goal; it prepares the ground for the tools that follow.

## What to build

1. **Board path resolution in `tools/`.**
   - Tool functions must not hard-code any data directory. Each board
     tool will take a `board_path` argument defaulting to
     `<workspace>/ralphman/data/board.db`.
   - `tools/registry.py`'s `execute_tool()` gains an optional
     `board_path: str | None = None` keyword argument, forwarded to board
     tool dispatch branches (the branches themselves come later; the
     parameter and its plumbing land now).
   - `ralph2/engine.py` flows the value from settings into
     `execute_tool()`. Add a `board_path` setting to `ralph2/settings.py`
     (default: `<workspace>/ralphman/data/board.db`, overridable the same
     way the other settings are). The server side already knows the data
     dir via `ralphman/paths.py`; nothing there needs to change.

2. **Defensive store import helper.**
   - Add a small helper (e.g. in a new `tools/board_support.py`) that
     imports `ralphman.board.BoardStore` defensively: on success returns
     a constructed store for the given `board_path`; on ImportError or
     any construction failure returns a clear error string suitable for a
     tool result. Board tools will use this so a missing/broken store
     degrades to an error message instead of crashing the loop.

3. **Registry wiring conventions.**
   - Document (module docstring in `tools/registry.py`) the three
     registration points a board tool must hit: the `TOOLS` list,
     `execute_tool()` dispatch, and `tool_metadata()` labelling.

4. **Duplicate-detection signatures in `tools/intent.py`.**
   - Add intent signatures for board tools:
     - per-card operations -> `board:<card_id>`
     - listing operations -> `board:list:<column-or-filter>`
   - The exact tool names will be `board_list`, `board_read`,
     `board_create`, `board_update`, `board_delete`, `board_move`,
     `board_history`, `board_events`, `board_query`, `board_stats`,
     `board_search`, `board_tag`, `board_link`, `board_comment`,
     `board_watch`. Wire the signature logic so it is ready for them
     (unit-test it directly; the tools themselves arrive in later
     changes).

## Constraints

- No behaviour change for the existing four tools.
- Keep everything dependency-free (stdlib only), matching the rest of
  `tools/`.
- Windows-friendly paths (the workspace runs on Windows).

## Definition of done

- `execute_tool()` accepts `board_path` and existing tool dispatch is
  unchanged; `ralph2/engine.py` passes the configured value.
- `tools/board_support.py` returns a working `BoardStore` for a real
  board path and a clear error string for a bogus one (both covered by
  tests).
- `tools/intent.py` produces the signatures above (unit-tested).
- All existing tests pass (`run_tests.py` at the repo root and the
  `ralphman` suite), plus new tests for the additions.
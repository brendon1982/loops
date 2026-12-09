# Progress — Goal 02: Expose board tool limits in the settings menu

## Done this iteration

1. **Settings keys** (`ralphman/settings.py`):
   - Added `boardQueryLimit` (default 100) and `boardSearchLimit`
     (default 20) to `DEFAULTS`.
   - Added both to `_INT_FIELDS` (integer validation).
   - Added range checks: both must be >= 1 ("Board query limit must be
     at least 1." / "Board search limit must be at least 1.").
   - No `build_ralph_args` change (chat-only keys, see decision below).

2. **Chat turn path**:
   - `ralphman/chat_api.py`: passes `query_limit=int(settings["boardQueryLimit"])`
     and `search_limit=int(settings["boardSearchLimit"])` into
     `chat_engine.run_chat_turn(...)`.
   - `ralphman/chat_engine.py`: `run_chat_turn` accepts new optional
     kwargs `query_limit` / `search_limit` (default `None`, like the
     existing knobs) and forwards them into `execute_tool(...)` via
     `tool_kwargs` when not None. Verified `tools/core.py::make_execute_tool`
     already accepts `query_limit=` / `search_limit=` (goal 01).

3. **Settings menu UI**:
   - `view-settings.html`: added "Board query limit" and "Board search
     limit" number inputs (`setting-board-query-limit`,
     `setting-board-search-limit`, min=1) after Max edit hunks.
   - `main.js`: registered both elements in the `el` registry.
   - `settings.js`: render/collect/validate both fields, mirroring the
     Python rules (integer, >= 1).

4. **Tests written (not yet run)**:
   - `ralphman/tests/test_settings.py`: `test_board_limit_defaults`
     (defaults 100/20) and `test_board_limit_fields_must_be_integers`
     (rejects "10", True, 0 for both fields).
   - `ralphman/tests/settings.test.js`: SETTINGS fixture extended with
     `boardQueryLimit: 100` / `boardSearchLimit: 20`; element registry
     extended; populate-form assertions; two new rejection tests
     ("Board query limit" / "Board search limit" below 1); save-payload
     assertions (25 / 5).

## CLI channel decision (goal item 5)

The board tools are chat-only: `ChannelParityTest` in
`ralphman/tests/test_settings.py` iterates its own `EXPECTED` map and
`Settings` dataclass fields — it does NOT scan `ralphman/settings.py`
`DEFAULTS` for extra keys, so adding `boardQueryLimit` /
`boardSearchLimit` to DEFAULTS does not require (and must not get)
matching `ralphman/loop/settings.py` fields or `ralph/cli.py` flags.
Decision: no loop settings or CLI flags; documented here. (Confirm by
running the parity test next iteration.)

## Verification (this iteration)

5. **Chat-engine pass-through tests** (`ralphman/tests/test_chat_engine.py`):
   - `test_board_query_limit_setting_reaches_execute_tool`: seeds 5 cards
     via `BoardStore(board_path=<tmpdir>/ralphman/data/board.db)`, runs a
     turn with `query_limit=2`, asserts the tool result contains
     "query ok (2 row(s), truncated, limit=2)" and the truncation marker.
   - `test_board_search_limit_setting_reaches_execute_tool`: same idea for
     `board_search` with `search_limit=2` (asserts
     "search ok (2 card(s), truncated, limit=2)").
   - Note: `BoardStore` has no `close()`; connections are per-operation.
6. **chat_api forwarding test** (`ralphman/tests/test_chat_endpoints.py`):
   - `test_send_forwards_board_limit_settings_to_turn`: stubs
     `run_chat_turn`, POSTs a message, asserts `query_limit == 100` and
     `search_limit == 20` (the DEFAULTS values) reach the turn kwargs.
7. **Test runs (all green)**:
   - `python -m unittest ralphman.tests.test_settings` — 50 tests OK
     (includes `ChannelParityTest`, confirming no loop settings / CLI
     flags are needed for the new keys).
   - `python -m unittest ralphman.tests.test_chat_engine` — 24 tests OK.
   - `python -m unittest ralphman.tests.test_chat_endpoints` — 18 tests OK.
   - `node ralphman/tests/run-all.js` — 11/11 files, 30/30 settings tests.
   - `python run_tests.py` — full suite PASS (tests, feeder, tools,
     ralphman, loop, js; total 119s).

## Acceptance criteria status

- [x] `boardQueryLimit` / `boardSearchLimit` in defaults, validation, and
      the settings menu (load, save, validate).
- [x] A chat turn dispatches `board_query` / `board_search` with the
      configured limits (proven by the new engine + endpoint tests).
- [x] Python and JS settings tests pass, including new coverage.
- [x] The full Python test suite passes.

Goal complete.

## Notes / gotchas

- `board_query` resolves `db="board"` to `store.board_path`, which is
  `resolve_board_path(None, workspace)` = `<workspace>/ralphman/data/board.db`;
  `BoardStore(path)` creates/migrates it on construction.
- `board_search` uses the FTS5 `card_search` index, populated by
  `BoardStore.create_card` (`_index_card`).
- Result strings to assert on: `query ok (N row(s)..., limit=L)` and
  `search ok (N card(s)..., limit=L)`.
- Workspace has uncommitted changes from this iteration (settings.py,
  chat_api.py, chat_engine.py, view-settings.html, main.js, settings.js,
  test_settings.py, settings.test.js) plus the pre-existing GOAL.md /
  PROGRESS.md edits and the deleted `goals/02-board-limits-in-settings-menu.md`.
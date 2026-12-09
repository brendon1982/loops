# Goal 11 progress

## State — DONE

The refactor is complete and verified. Full suite: **329 tests OK**
(`python -m unittest discover -s tests -p "test_*.py"` from `ralphman/`).

Final module sizes:

- `server.py` — 290 lines (thin router: handler, routing, settings
  helpers, `main()`) — under the ~400-line target.
- `board_api.py` — 532 lines (helpers + board route bodies; ~30 lines
  over the ~500 soft target — documented deviation).
- `goals_api.py` — 314, `chat_api.py` — 204, `paths.py` — 165,
  `processes.py` — 253, `scheduler_service.py` — 170, `sse.py` — 129,
  `index_render.py` — 41.

## What this iteration accomplished

- Fixed `tests/test_server.py` `MainArgsTest`: patch targets moved from
  `server.ensure_goals_dir` to `goals_api.ensure_goals_dir` (added
  `import goals_api`). 34 tests OK.
- Added `goals_api` to `tests/test_module_split.py` smoke test
  (ensure_goals_dir, list_goals, read_goal, read_log, list_runs,
  read_run, validate_run_id, MAX_FILE_SIZE, LOG_TAIL_BYTES). 9 tests OK.
- Trimmed `server.py` from 550 to 290 lines by moving the per-domain
  HTTP route bodies verbatim into the domain modules:
  - `board_api.handle_board_get/post/put/delete` (+ `_query_params`
    helper; added `unquote` import).
  - `chat_api.handle_chats_get/post/delete` (added `json`, `unquote`,
    `ChatNotFoundError` imports).
  - `goals_api.handle_goals_get/post/put/delete` + `handle_runs_get`
    (added `unquote` import).
  - `do_GET`/`do_POST`/`do_PUT`/`do_DELETE` are now thin dispatchers.
  - Removed now-unused `unquote`, `ChatNotFoundError`, and the
    `board_module` reconciliation block from `server.py` (no test or
    module references `server.board_module`); kept the `TurnBusyError`
    re-export.
- Restored the deleted goal file: `git checkout -- goals/11-refactor-server.md`.
- Re-ran the full suite after all changes: 329 tests OK.

## Deviations from the goal (for the commit message)

- `board_api.py` is 532 lines (~30 over the ~500 soft target) because
  the board route bodies live there; acceptable, no module is a
  monolith.
- `goals_api.py` was added beyond the suggested layout (goals-folder,
  loop-history and feeder-log helpers).
- Test patch targets moved to owner modules: `server.chat_store` ->
  `paths.chat_store`, `server.SSE_HEARTBEAT_SECONDS`/`sse_shutdown` ->
  `sse.`, `server.chat_engine`/`turn_manager_module`/`event_bus_module`
  -> `chat_api.`, `server.ensure_goals_dir` -> `goals_api.`.

## Next step

None — goal achieved. Commit and output COMPLETE.

# Goal 11 progress

## State — DONE (re-verified)

The refactor is complete, committed (e9157df), and re-verified this
iteration: full suite **329 tests OK**
(`python -m unittest discover -s tests -p "test_*.py"` from `ralphman/`).

## Definition of done — checklist

- `server.py` is 290 lines (< ~400) and contains only the handler,
  routing, settings helpers, and `main()`.
- Module sizes: `board_api.py` 532 (documented deviation, ~30 over the
  ~500 soft target), `goals_api.py` 314, `chat_api.py` 204,
  `processes.py` 253, `scheduler_service.py` 170, `paths.py` 165,
  `sse.py` 129, `index_render.py` 41.
- No behaviour changes: HTTP API, CLI, and all tests behave as before.
- Smoke test `ralphman/tests/test_module_split.py` imports every new
  module and asserts public names exist.
- Test patch targets moved to owner modules (noted in commit message):
  `server.chat_store` -> `paths.`, `server.SSE_HEARTBEAT_SECONDS` /
  `sse_shutdown` -> `sse.`, `server.chat_engine` / `turn_manager_module`
  / `event_bus_module` -> `chat_api.`, `server.ensure_goals_dir` ->
  `goals_api.`.

## This iteration

- Ran the full suite from `ralphman/`: 329 tests OK (twice).
- Ran the workspace-root suite (`tests/`): 27 tests OK.
- Restored the deleted goal file (`git checkout -- goals/11-refactor-server.md`).
- Recorded this verification in PROGRESS.md.
- Note: `test_migrations.py` / `test_board_migrations.py` fail when run
  as a *single* module from inside `ralphman/` (their `from ralphman
  import ...` relies on the workspace root being importable, which the
  full-suite run provides). This is pre-existing and unrelated to the
  refactor; the full suite passes.

## Next step

None — goal achieved. Commit and output COMPLETE.

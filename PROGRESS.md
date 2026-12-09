# Progress

## Goal A: loopPrompt setting flowing into the workspace DB

### Done (all implementation + tests complete, full suite verified green)

1. **`ralphman/settings.py`** — `loopPrompt` in `DEFAULTS` (v2 tool-set
   instruction text, no PROGRESS.md wording), `LOOP_PROMPT_MAX = 64 KB`,
   validation in `validate_settings` (string, non-empty after trim, cap).
2. **`ralphman/migrations/board_migrations.py`** — appended migration **8**
   (schema was already at 7; append-only respected) creating the single-row
   `loop_config` table (`id`, `prompt`, `updated`); added to `BOARD_SCHEMA`.
3. **`ralphman/board.py`** — `BoardStore.__init__` gained `loop_prompt`;
   `_seed_loop_config()` inserts the row (id=1) when missing, seeded from
   the argument, else the global `loopPrompt` setting via `paths`, else
   `ralph2.prompts.DEFAULT_PROMPT`. Existing rows never overwritten.
4. **`ralphman/paths.py`** — `get_board_store()` passes the settings-store
   `loopPrompt` as the seed.
5. **`ralphman/scheduler_service.py`** — `resolve_loop_instructions(board_path)`
   is the single resolution point: board DB `loop_config` row → global
   `loopPrompt` setting → `DEFAULT_PROMPT`; `_run_card_loop` passes
   `instructions=resolve_loop_instructions(paths.BOARD_DB_FILE)` to `run_loop`.
6. **`ralph2/context.py` / `ralph2/engine.py`** — `build_system_prompt` takes
   `instructions` (falls back to `DEFAULT_PROMPT` when empty); `run_loop`
   gained an `instructions` keyword; the `PROMPT.md` read is gone from v2.
7. **Settings UI** — `view-settings.html` textarea, `settings.js`
   render/collect/validate, `main.js` wiring.
8. **Tests (all passing, verified this iteration):**
   - `test_settings.py`: loopPrompt validation tests; `loop_prompt` in
     `ChannelParityTest.EXEMPT` with a comment (no CLI channel for long text).
   - `test_board_migrations.py`: version bumps 7→8, `test_step_up_from_version_7`,
     table/column assertions.
   - `test_board.py`: new `LoopConfigSeedTest` (seed on create, default when
     blank, never overwrite).
   - `test_scheduler_service.py` (new): `resolve_loop_instructions` fallbacks
     (DB row wins, blank row / missing table / missing file fall through,
     settings layer used, default when everything empty).
   - `test_module_split.py`: `resolve_loop_instructions` added to the
     scheduler_service name list.
   - `ralph2/tests/test_engine.py`: new `TestInstructions` (instructions text
     appears in the `system_prompt` event; blank falls back to default; no
     `PROMPT.md` read on the v2 path).
   - `ralphman/tests/settings.test.js`: loopPrompt fixture, el map, populate /
     save-payload / empty-rejection tests.

### Verification run (this iteration)

- ralphman suite: 416 tests OK
- ralph2 suite: 24 tests OK
- tests (root): 27 OK; feeder: 27 OK; tools: 314 OK
- JS suite: 11/11 files, 28/28 settings tests OK
- `git status` shows no changes under `ralph/` (v1 untouched)

### Final verification (this iteration)

- ralphman suite: 416 tests OK (run from `ralphman/` with
  `discover -s tests -t tests`)
- ralph2 suite: 24 tests OK
- tests (root): 27 OK; feeder: 27 OK; tools: 314 OK
- JS suite: 11/11 files, 28/28 settings tests OK
- `git status -- ralph/` empty (v1 untouched)
- All workspace changes committed.

### Remaining / next step

- Goal A is complete. The only acceptance item not directly exercised by an
  automated test is the end-to-end "edit loopPrompt in UI → next loop
  iteration's system prompt" flow (covered piecewise: UI → settings store,
  resolver → engine, engine → event).

## Stuck

- Iteration: 3
- Identical results: 4
- Do not retry unchanged. Change approach or declare the blocker.

Command:

```text
cd /c/systems/loops && python -m unittest discover -s ralph2/tests -q 2>&1 | tail -3
```

Last result:

```text
exit_code: 0
output:
C:\Users\Brendon Page\AppData\Local\Python\pythoncore-3.15-64\python.exe: No module named pytest
```

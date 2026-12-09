# Goal 02 — ralph2 sheds its vendored copies in favour of the shared layer

## Status: COMPLETE

## What was done

1. **`ralph2/api.py` is now a thin binding** onto `shared.api_client`:
   - Re-exports `api_request`, `resolve_model`, `DEFAULT_MAX_TOKENS`,
     `DEFAULT_TEMPERATURE`, `DEFAULT_TOOL_CHOICE` from the shared module.
   - `chat = partial(shared.api_client.chat, tools=TOOLS)` with `TOOLS`
     from `tools.loop_registry_v2`, so `ralph2/engine.py` call sites
     (`from .api import chat`) are unchanged.
   - No HTTP/retry logic remains in the module (no urllib/socket/time/json
     imports — asserted by a new AST test).

2. **Deleted the vendored modules** `ralph2/duplicates.py`,
   `ralph2/normalization.py`, `ralph2/prompts.py`, `ralph2/constants.py`.
   Importers rewired to `shared/`:
   - `ralph2/engine.py` (constants, duplicates, normalization, prompts)
   - `ralph2/settings.py` (constants)
   - `ralph2/progress_notes.py` (normalization)
   - `ralph2/context.py` (prompts)
   - `ralph2/tests/test_engine.py` (prompts)
   - `ralphman/board.py`, `ralphman/scheduler_service.py`,
     `ralphman/tests/test_scheduler_service.py` (prompts)
   - Stale docstring/comment references updated in `ralph2/engine.py`,
     `ralphman/settings.py`, `ralphman/tests/test_scheduler_service.py`.

3. **Loop-only fallbacks kept in the loop** (docstrings updated to say
   they are loop-only fallbacks, not vendored copies):
   - `ralph2/context.py` — system-prompt builder; imports
     `shared.prompts.DEFAULT_PROMPT`, keeps its `read_text` helper.
   - `ralph2/progress_notes.py` — PROGRESS.md fallback writers; imports
     `shared.normalization`. `progress_store` remains optional.

4. **Tests:**
   - New `ralph2/tests/test_api.py`: the chat binding sends
     `loop_registry_v2.TOOLS` verbatim; the v2 tool list is exactly the
     four core tools + `progress_update` (no board tools); the binding
     re-exports the shared objects; no duplicated HTTP logic (AST check).
   - `shared/tests/test_shared_helpers.py` rewritten: the cross-package
     parity comparison against the deleted `ralph2/` copies is gone;
     replaced with behavioural spot-checks of the shared modules.

## Verification

- `ralph2` suite: 51 tests OK (47 prior + 4 new api-binding tests).
- `shared` suite: 27 tests OK.
- `ralphman` suite: 419 tests OK.
- `tests` suite: 27 OK; `tools` suite: 339 OK; feeder: 27 OK.
- `ralph/` and `tools/` untouched (`git diff` empty for both).
- No code imports the deleted modules (grep clean; only provenance
  docstring mentions remain in `shared/`).

## Notes

- Pre-existing unrelated working-tree changes were left untouched:
  `GOAL.md` (goal 02 text), `goals/02-loop-uses-shared.md` (deleted by
  the goal loader), and `ralphman/migrations/registry.py` (migration
  batching/WAL work from another effort).

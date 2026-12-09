# Progress

## Iteration (Goal 00: shared layer) — verification pass

### Accomplished
The shared layer was built and committed in the previous iteration
(commit `a1172f1`). This iteration verified every acceptance criterion
and recorded the results.

### Verification (all run this iteration)
- `shared/` exists with `__init__.py`, `api_client.py`, `duplicates.py`,
  `normalization.py`, `prompts.py`, `constants.py`, and `shared/tests/`
  (`test_api_client.py`, `test_shared_helpers.py`).
- `shared/api_client.py` imports only stdlib (`json`, `socket`, `time`,
  `urllib.error`, `urllib.request`) — no registry, no `ralph/`, `ralph2/`,
  `ralphman/`, or `tools/` imports (also enforced by an AST-based test).
- `chat()` signature requires `tools: list[dict]` (positional, before the
  defaulted params) and passes it verbatim into the payload; tests assert
  this and that `tools` is required.
- `resolve_model` ported from `ralph/api.py`, keeps `SystemExit` when no
  models are returned.
- Test suites, all green:
  - `shared/tests`: 28 tests OK
  - `tests`: 27 tests OK
  - `feeder` (`test_ralph_feeder`): 27 tests OK
  - `tools`: 339 tests OK
  - `ralphman`: 417 tests OK
  - `js` (`node ralphman/tests/run-all.js`): 28 passed, 11/11 files OK
- `git status` shows no changes under `ralph/` or `ralph2/`; nothing was
  deleted (ralph2 vendored copies stay in place for goal 02).

### Status
Goal 00 complete. Goals 01–04 remain in `goals/` for subsequent iterations.
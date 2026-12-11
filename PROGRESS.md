# Progress

## Goal T3: Logs screen — shared completion-only iteration totals — DONE

All work completed and verified this iteration. Full suite passes:
`python run_tests.py` → 69 python modules, 1466 tests, 0 failures; JS
66/66.

### Changes

1. **`ralphman/goals_api.py`** — `_iteration_tokens` now folds each
   exported assistant event's usage through the T1 shared helper
   (`shared.token_usage.accumulate`) and returns only
   `total["completion"]` (completion-only, matching the engine's T2
   semantics). The `None` contract is preserved: `None` when no event
   carries usable usage. Docstrings updated (function + the
   `read_run` comment). Added the workspace-root sys.path bootstrap
   (same pattern as `chat_engine.py`) so `shared.token_usage` imports
   in server mode.

2. **Consistency test** — new
   `ralphman/tests/test_logs_tokens_consistency.py`: runs the real loop
   engine (FakeChat with known usage) into a card's goal DB via
   `SqliteEventSink`, exports with the real `LogExporter`, and asserts
   the engine-recorded `iterations.tokens` equals the Logs screen's
   recomputed `goals_api.read_run` `iteration_tokens`. Covers the
   completion sum (70), a growing-prompt regression (120, not 7940),
   and the no-usage `None` case.

3. **UI (`ralphman/static/js/runs.js`)** — iteration-list label changed
   from "N tokens" to "N out tokens" (completion-only). Comments
   updated. `board-pipeline.js` keeps its plain "N tokens" pipeline-step
   label (out of scope; no behavioural change required).

4. **Tests updated** —
   - `ralphman/tests/test_server.py` `ReadRunTokensTest`: expectations
     now completion-only (30/5 instead of 180/10); added
     `test_growing_prompt_is_not_summed` (120, not 7620) and
     `test_malformed_usage_is_skipped`.
   - `ralphman/tests/runs.test.js`: expects "48.2k out tokens".

### Verification

- `python -m unittest ralphman.tests.test_logs_tokens_consistency` — 3/3 OK
- `python -m unittest ralphman.tests.test_server.ReadRunTokensTest` — 4/4 OK
- `node ralphman/tests/run-all.js` — 66 passed, 0 failed
- `python run_tests.py` — PASS (python + js)

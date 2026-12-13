# Progress — Goal 21: first-class `feature_stop` tool

## Status: COMPLETE — implemented, tested, full suite green

## What was built

1. **`tools/feature_stop_support.py`** (new, Option A): shared stop core
   - `feature_in_flight(store, feature_id, scheduler)` — scheduler running
     and its current card carries the feature's id (CardNotFoundError
     degrades to False).
   - `stop_feature_loop(store, feature_id, scheduler)` -> `(ok, message)`;
     feature-not-found degrades to a message; reuses
     `goal_stop_support.request_stop` for the cancel-event call (no
     duplicated logic) and shares the `MSG_SCHEDULER_NOT_RUNNING` /
     `MSG_NO_LOOP_RUNNING` constants; adds
     `MSG_NO_LOOP_FOR_FEATURE = "No loop is running for this feature."`.
2. **`tools/feature_tools.py`**: `TOOL_SPEC_STOP` +
   `feature_stop(store, feature_id, scheduler=None)` with the
   `_resolve_scheduler()` seam (same pattern as `goal_stop`); spec
   appended to `FEATURE_TOOL_SPECS` after delete. Success string:
   "Loop stop requested for feature <id> (<title>); the scheduler keeps
   running and will pick the next queued goal." File is 485 lines
   (< 500).
3. **`ralphman/board_api/features.py`**: `stop_feature` now delegates to
   `stop_feature_loop` (lazy import, like `cards.py`); `_feature_in_flight`
   is a thin wrapper over the shared `feature_in_flight` (still
   re-exported from `board_api/__init__.py`; `move_feature` guard
   unchanged). Unused `board_module` import removed.
4. **Registration** (chat-only, never the loop registry):
   - `_FEATURE_DISPATCH` in `tools/core/board_dispatch.py`
   - `FEATURE_TOOLS` + `FEATURE_CARD_TOOLS` in `tools/core/registry_names.py`
   - `FEATURE_CARD_TOOLS` in `tools/intent/cards.py` (per-feature intent
     signature `feature:<id>`)
5. **Tests**:
   - New `tools/test_feature_stop.py` (10 tests): happy path, unknown
     feature, missing id, scheduler not running, no scheduler at all,
     other feature's loop, no current card, `stop_current()` False,
     chat-registry dispatch (fake injected at `_resolve_scheduler`),
     loop-registry blindness.
   - Exact-list updates: `tools/test_tools_registries.py`,
     `tools/test_tools_dispatch.py` (inserted `feature_stop` after
     `feature_delete`), `tools/test_feature_tools.py`
     (`FEATURE_TOOL_NAMES`), and `ralphman/tests/test_chat_engine_tools.py`
     (registry count 38 -> 39).

## Verification

- `python -m unittest tools.test_feature_stop tools.test_feature_tools
  tools.test_tools_registries tools.test_tools_dispatch` — 87 tests OK.
- `python -m unittest ralphman.tests.test_features_api` — 33 tests OK
  (endpoint refactor keeps 404/409/200 behavior).
- `python -m unittest ralphman.tests.test_chat_engine_tools` — OK.
- Full suite: `python run_tests_parallel.py` — **PASS**, 177 modules,
  2153 tests, 0 failures.

## Constraints honored

- Pure addition; no existing tool behavior changed.
- Tool does not import `ralphman.board_api`; `ralphman` import is
  defensive (scheduler resolution only).
- Stop mechanism shared with Goal 20 via `goal_stop_support.request_stop`.
- No goal/file numbers in comments; all files under 500 lines.

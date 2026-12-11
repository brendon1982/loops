# Progress

## Goal 31: feature_watch tool — DONE (committed 5488d56)

All scope items implemented and verified; full suite green.

### What was built

- **`tools/feature_watch.py`** (new): the `feature_watch` tool on top of
  the Goal 28 shared contract (`tools/watch_support.py`).
  - `feature_watch(store, feature_id, until=None, chat_id=None)` —
    registers a subscription and returns immediately
    ("subscription #N created; ...").
  - Conditions: `complete`, `attention`, `any` (alias for the default
    `left_running`); invalid values return `error: ...` strings.
  - `format_feature_result(store, feature_id, ...)` — the bounded
    fired-result formatting (Goal 29 consumes it): feature record
    (status, needs_attention, description), recent history rows, and a
    pipeline-run summary; every section best-effort/bounded.
- **`tools/watch_support.py`**: added `CONDITION_ALIASES` so `any` is
  stored as `left_running` for the feature kind (goal 31's alias
  requirement); goal vocabulary unchanged.
- **`tools/core.py`**: `feature_watch` added to `FEATURE_TOOLS` and
  `FEATURE_CARD_TOOLS`; the watch dispatch branch now covers both
  `goal_watch` and `feature_watch` (forwards `chat_id`); labelling via
  the existing `_feature_label` path.
- **`tools/chat_registry.py`**: `FEATURE_WATCH_TOOL_SPECS` appended
  (before `chat_rename`); docstrings updated. Chat-only — loop
  registries untouched.
- **`tools/intent.py`**: `feature_watch` added to `FEATURE_CARD_TOOLS`
  (intent signature `feature:<feature_id>`); docstring updated.
- **`tools/loop_registry.py`**: docstring only.

### Tests

- **`tools/test_feature_watch.py`** (new, 30 tests): registration
  (immediate return, pending row with target_kind `feature`, default
  `left_running`, `any` alias, no-polling source check, durability),
  condition predicates against real DB state, errors (missing
  feature_id/chat_id, unknown feature, invalid `until`), expiry via
  `expire_pending_for`, result formatting (record/history/pipeline,
  bounded slices, vanished-feature degradation), chat-registry
  dispatch, loop-registry rejection, intent signatures.
- Updated existing registry-order tests: `tools/test_tools.py` (two
  tool-name lists) and `ralphman/tests/test_chat_engine.py` (27 -> 28
  tools, added `feature_watch` assertion).

### Verification

- `python -m unittest tools.test_feature_watch tools.test_goal_watch
  tools.test_tools tools.test_intent` — 149 tests OK.
- `python run_tests.py` — all 64 modules PASS, no failures.

### Next step

None — the goal is fully achieved and committed (5488d56). Full suite
re-verified green (64/64 modules PASS) before the commit.
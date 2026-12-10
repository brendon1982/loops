# Progress — Goal 11: Features API and chat tools

## Iteration 2 — COMPLETE: all remaining work done, full suite green

### Done this iteration

1. **Fixed `feature_history`** (`ralphman/board_api.py`): removed the
   existence check — history rows live in `card_history` and survive
   feature deletion by design (mirrors card history). Updated
   `test_feature_history_unknown_is_404` -> `test_feature_history_unknown_is_empty`
   (expects 200 + empty list). `ralphman.tests.test_features_api`: 33/33 OK.
2. **SSE feature-event tests** (`ralphman/tests/test_board_sse.py`):
   added `test_board_channel_receives_feature_lifecycle_publishes` —
   subscribes to the `board` channel, then create/update/move/delete a
   feature and asserts `feature_created`, `feature_updated`,
   `feature_moved`, `feature_deleted` frames (plus payload checks).
   Note: feature statuses are draft/running/reviewing/complete/attention
   (no `todo` — that's the card column vocabulary). 10/10 OK.
3. **`tools/test_feature_tools.py`** (new, 30 tests): direct-function
   tests for all five tools (happy paths, validation errors, unknown
   ids, limits, cascade delete, history survival), `board_create` with
   `feature_id` via dispatch, broken-store degradation, and loop-registry
   blindness. All OK.
4. **Bug fix found by the new tests** (`tools/core.py`): the
   `board_create` dispatch lambda did not forward `feature_id` to
   `board_tools.board_create`. Fixed.
5. **`ralphman/tests/test_chat_engine.py`**: registry-count regression
   test updated 19 -> 24 tools (five feature tools added); also asserts
   `feature_create` is in the chat registry.
6. **Full Python + JS suite**: `python run_tests.py` — all suites PASS
   (tests, feeder, tools, ralphman, loop, js).
7. **Acceptance check**: loop registry sees zero `feature_*` tools;
   chat registry sees all five.

### Acceptance criteria status

- [x] Feature CRUD + move + history endpoints work with validation and SSE events.
- [x] Chat bot can create features, list/read/update them, and create goal cards attached to a feature.
- [x] Loops still have no board access (registry unchanged — verified).
- [x] The full Python test suite passes.

Goal 11 is complete. Committed.

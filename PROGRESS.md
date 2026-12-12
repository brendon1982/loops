# Progress — feature_rerun_pipeline chat tool

## Done

- **New tool module** `tools/feature_rerun_tools.py` (~160 lines):
  - `TOOL_NAME_RERUN = "feature_rerun_pipeline"`, `TOOL_SPEC`
    (`feature_id` string, required, `additionalProperties: False`),
    `FEATURE_RERUN_TOOL_SPECS`.
  - `feature_rerun_pipeline(store, feature_id) -> str`: validates the
    feature exists; refuses when the latest pipeline run is `running`
    (error names the run id); accepts `reviewing` or `attention`
    (refuses any other status); on success publishes
    `events_log.publish(FEATURE_REVIEWABLE_TOPIC, ...)` with
    `contract.make_feature_reviewable(feature_id, first_card_id_or_None)`
    (same contract as the rollup hook in
    `ralphman/coordinator/publishing.py`), clears `needs_attention=0`,
    strips the trailing `[attention] ...` note from the description,
    and returns a confirmation string. All errors are `error:` strings.
- **Wiring**:
  - `tools/chat_registry.py`: `FEATURE_RERUN_TOOL_SPECS` appended to
    `TOOLS` (chat-only; never in the loop registries).
  - `tools/core/registry_names.py`: name added to `FEATURE_TOOLS` and
    `FEATURE_CARD_TOOLS` (mirroring `feature_update`).
  - `tools/core/board_dispatch.py`: dispatch entry mirroring the
    `feature_update` lambda.
  - `tools/intent/cards.py`: name added to `FEATURE_CARD_TOOLS` (the
    module documents it stays in sync with registry_names).
- **Tests** `tools/test_feature_rerun_tools.py` (12 tests): happy path
  (durable `feature.reviewable` row asserted via the
  `events_log.set_default_log` seam on the test's board db, cardId
  first-card/None, flag + note cleared), in-flight refusal, draft /
  complete / running refusals, attention-with-flag acceptance, missing
  / unknown feature errors, chat-registry dispatch, loop-registry
  blindness.
- **Existing test updates** (registry membership assertions only):
  `tools/test_tools_dispatch.py`, `tools/test_tools_registries.py`
  (tool-name lists), `ralphman/tests/test_chat_engine_tools.py`
  (TOOLS count 36 -> 37).

## Verification

- `python -m unittest tools.test_feature_rerun_tools` — 12/12 OK.
- `python -m unittest tools.test_feature_tools tools.test_feature_watch`
  — 72/72 OK.
- `python run_tests_parallel.py` — VERDICT: PASS (155 modules, 1980
  tests, 0 failures).

## Constraints honored

No HTTP endpoint, no board UI changes, no automatic re-triggering
(housekeeping sweep untouched), no behavior changes to existing tools
or the coordinator. New files under 500 lines.

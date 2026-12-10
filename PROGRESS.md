# Progress — Goal 12: Review pipeline settings

## Done

- **Settings keys** (`ralphman/settings.py`):
  - `reviewPipeline` default: two steps (`architecture`, `code`), each
    with `name`, `systemPrompt`, `model`, `maxIterations`, `maxSteps`.
  - `maxPipelineRounds`: default 5.
  - Validation: `validate_review_pipeline` / `_validate_pipeline_step`
    reject non-list pipelines, non-object steps, missing/empty
    `name`/`systemPrompt`, non-string `model`, non-positive/non-int
    `maxIterations`/`maxSteps`; steps are normalised (trimmed) on save.
    `maxPipelineRounds` must be an int >= 1.
  - `default_settings()` now deep-copies so nested pipeline steps are
    not shared between copies.
- **Layered resolver**: `resolve_review_pipeline(settings, feature=None)`
  reads only the global layer today; docstring documents the intended
  global → workspace → per-feature layering and instructs callers to
  always go through it.
- **Settings UI**:
  - `view-settings.html`: max-rounds number input, `#pipeline-steps`
    container, "Add step" button.
  - `settings.js`: pipeline editor (state array mirrored to DOM rows),
    per-step name/systemPrompt/model/maxIterations/maxSteps inputs,
    Up/Down/Remove buttons, client-side validation mirroring the
    Python rules, collect() emits trimmed steps (empty caps omitted).
  - `main.js`: element registry entries for the new controls.
- **Tests**:
  - `ralphman/tests/test_settings.py`: defaults, validation (bad list,
    bad steps, missing fields, bad caps, normalisation), resolver
    (global layer, feature arg ignored, fresh copy, malformed raises),
    store round-trip + rejected-save-keeps-file.
  - `ralphman/tests/test_server.py`: pipeline round-trip through
    `save_settings`/`get_settings`.
  - `ralphman/tests/settings.test.js`: rendering, add/remove/reorder,
    payload flow, validation errors, reset.

## Verification

- `python run_tests.py` — total PASS (all suites incl. ralphman + js).
- `node ralphman/tests/run-all.js` — 11/11 files, settings.test.js 41/41.

## Next step

- None for this goal: all acceptance criteria are met and verified.
  The only remaining action is the final local commit (done in the
  working phase, not this one).

## Notes

- Review pipeline is server-side only (consumed by the goal-14
  coordinator); no CLI flag / loop-settings change, consistent with
  the `boardQueryLimit` precedent. `ChannelParityTest` only covers
  `ralphman/loop/settings.py` fields, so no exemption was needed.
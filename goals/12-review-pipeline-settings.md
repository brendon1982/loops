# Goal 12: Review pipeline settings

Add the review pipeline configuration to the settings system: a
global `reviewPipeline` (ordered list of review steps) and
`maxPipelineRounds`, with validation, a settings-UI editor, and
scaffolding for layered resolution (global → workspace → per-feature)
where only the global layer is implemented now.

Depends on: nothing (can run in parallel with goals 10-11).

## Context — the existing patterns to copy

- `ralphman/settings.py`: `DEFAULTS` dict, field-type tables,
  `validate_settings`, `build_ralph_args` (CLI channel). Note the
  `ChannelParityTest` convention: every key must exist in every
  channel that consumes it — the review pipeline is server-side only
  (never a loop CLI flag), so document that decision if parity
  requires it (see how `boardQueryLimit` was handled).
- `ralphman/static/partials/view-settings.html`,
  `ralphman/static/js/main.js`, `ralphman/static/js/settings.js`:
  the settings screen pattern (element registry, load/save mapping,
  client-side validation).
- `ralphman/loop/settings.py`: engine-path settings dataclass — the
  pipeline config is consumed by the coordinator (goal 14), not the
  loop engine, so no loop-settings change is expected.

## What to build

1. **Settings keys** (`ralphman/settings.py`):
   - `reviewPipeline`: JSON array of step objects. Each step:
     `name` (required, non-empty), `systemPrompt` (required,
     non-empty), optional `model` (string), optional `maxIterations`
     / `maxSteps` (ints, positive). Ship a sensible default pipeline
     (e.g. an architecture review step and a code review step) so
     the system works out of the box.
   - `maxPipelineRounds`: int, default 5, must be >= 1.
   - Validation: reject malformed JSON, missing/empty required
     fields, non-positive ints; normalise on save.

2. **Layered-resolution scaffolding**: a resolver function
   (e.g. `resolve_review_pipeline(settings, feature=None)`) that
   today only reads the global layer but is structured so workspace
   and per-feature layers can be added without changing callers
   (document the intended layering in the docstring).

3. **Settings UI**: a pipeline editor in the settings view — list of
   steps with add/remove/reorder, per-step name/systemPrompt/model/
   caps fields, plus the max-rounds input. Keep it simple (no
   drag-and-drop required; up/down buttons are fine). Client-side
   validation mirroring the Python rules.

4. **Tests**:
   - Python: defaults, validation (good/bad JSON, missing fields),
     resolver returns the global layer, save/load round-trip.
   - JS: extend `ralphman/tests/settings.test.js` for the new
     fields and editor behaviour.

## Acceptance criteria

- [ ] `reviewPipeline` and `maxPipelineRounds` live in settings
      defaults, validation, load/save, and the settings UI.
- [ ] The resolver is layered-ready but global-only.
- [ ] Python and JS settings tests pass, including new coverage.
- [ ] The full Python test suite passes.

# board-pipeline.js — helper adoption findings

## Summary
Strong adopter (h(), makeToggle, metaLine, formatTokens,
formatDurationSeconds, createSeqTracker, renderList/renderEmpty,
wireTabs, displayName). Three small leftovers: one `innerHTML = ""`,
two hand-rolled `" · "` run-line strings, and a local `formatDuration`
wrapper that is fine but worth noting. Effort: trivial.

## Opportunities
- **Location**: `renderFeaturePipeline` (~L184).
  **What it does now**: `el.featurePipeline.innerHTML = ""`.
  **Helper that fits**: `clear(el.featurePipeline)` — consistency with
  the rest of the board modules.
  **Risk/effort**: trivial.
- **Location**: `buildPipelineRun` (~L207–209) and `updateRunLine`
  (~L384–385).
  **What it does now**: both build
  `"Round N — status · outcomeSummary(run)"` by hand with
  `" \u00b7 "` concatenation, and the two copies must stay in sync.
  **Helper that fits**: `metaLine("Round " + (run.round || 0) + " \u2014 "
  + (run.status || "?"), outcomeSummary(run))` — or better, extract a
  local `runLineText(run)` used by both call sites (the duplication
  between the two functions is the real issue; the helper is just the
  joiner).
  **Risk/effort**: trivial; tests may assert the exact line text —
  `metaLine` produces the identical string, so no change.
- **Location**: `formatDuration(started, finished)` (~L112).
  **What it does now**: guards nulls then delegates to
  `formatDurationSeconds(Math.max(0, finished - started))`.
  **Helper that fits**: already the right layering — a null-guard
  wrapper over the format.js helper. No change; noted so future goals
  don't "fix" it.

## Non-candidates
- `stepMetaText` (~L118) / `updateStepLine` (~L389) already use
  `metaLine`; the two part-lists differ (updateStepLine has no
  duration/tokens because the SSE payload lacks them) — not a dup.
- `COLUMN_LABELS` (~L44) is a feature-status map, deliberately
  separate from board-helpers' `GOAL_COLUMN_LABELS` (different domain:
  draft/running/reviewing/complete/attention vs goal columns).
- `appendPipelineEvent`'s placeholder-drop logic (~L313–330) is
  container-specific (keeps the attention block); `renderEmpty` can't
  absorb it.

## Suggested goal slice
The `clear()` + run-line `metaLine` items join the dom.js consistency
sweep (the first slice in INDEX.md).
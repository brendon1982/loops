# settings.js — helper adoption findings

## Summary
settings.js uses renderList and domSetMessage (via a local setMessage
wrapper). Remaining opportunities are mostly cosmetic h() conversions
in buildPipelineRow, plus two small consistency items (hidden toggles,
the duplicated pipeline-step "clean" object builder).

## Opportunities
- **Location**: `setMessage` (~L100-102).
- **What it does now**: `domSetMessage(el.settingsMessage, text, isError ? "error" : undefined)`
  — a boolean-shaped wrapper over the severity-shaped helper.
- **Helper that fits**: already adopted correctly; the boolean→severity
  mapping is the only adaptation. Optional: drop the wrapper and call
  `domSetMessage` directly at the ~8 call sites, or keep it. Same shape
  exists in goals.js.
- **Risk/effort**: trivial; churn-only.

- **Location**: `markModified` (~L209-210): `el.pipelineModifiedDot.hidden = !pipelineDiffers`.
- **What it does now**: hand-rolled hidden toggle (single site).
- **Helper that fits**: `setHidden(node, bool)` (dom.js).
- **Risk/effort**: trivial.

- **Location**: `buildPipelineRow` (~L235-337).
- **What it does now**: ~100 lines of `elDocument.createElement` chains
  for inputs/buttons.
- **Helper that fits**: `h()` would shorten it, BUT h() uses the global
  `document`, and settings.js deliberately supports an injected
  `deps.document` for tests. Adoption requires either extending h()
  with a document option ("new helper needed" variant, e.g.
  `h(tag, props, children, doc)`) or leaving this builder alone.
- **Risk/effort**: needs-design if adopted; otherwise skip. The
  injected-document contract is tested.

- **Location**: `pipelineModified` (~L183-197) and `collect`'s
  reviewPipeline mapping (~L398-410).
- **What it does now**: the same step-cleaning object builder
  (`{name, systemPrompt, model}` trimmed + optional int fields) written
  twice in the same file.
- **Helper that fits**: no shared-helper match (file-local); extract a
  local `cleanStep(step)` — trivial DRY win inside settings.js, not a
  helper-adoption item per se.
- **Risk/effort**: trivial.

## Non-candidates
- `render` (~L104-149) / `collect` (~L366-412) field-by-field
  value/Number/String mapping: table-driven refactor possible but the
  MODIFIED_FIELD_SPECS table already covers the diff-marking need;
  converting render/collect to a spec table is a redesign, not helper
  adoption.
- `validate` (~L414-517): mirrors server rules; no client helper match.
- `nextStepKey` (~L218-221): trivial counter, fine.
- `moveStep`/`removeStep`/`addStep` (~L343-364): array splices, no match.

## Suggested goal slice
settings.js contributes only trivial items (setHidden, optional
setMessage-wrapper cleanup, local cleanStep) to the consistency sweep.
The h()-with-injected-document question is a separate decision; default
recommendation is to leave buildPipelineRow as-is.
# Goal H3: Shared parseUsage helper for chat and runs usage readouts

Third goal of the helper-adoption series (H1–H5), from
`investigations/helper-adoption-recon/` (chat.md, runs.md). Independent
of H1–H2; can run in parallel or any order.

## Background

`chat.js` `buildUsageReadout` (~L285-303) and `runs.js`
`buildUsageMeta` (~L340-353) both parse an OpenAI-style usage dict
(`prompt_tokens`/`completion_tokens`, guarding non-numeric values) and
format with `formatTokens`. The *rendered strings* differ (chat adds a
cached suffix and a hover title; runs uses ↑/↓ arrows) and should stay
per-view — but the parsing/guarding is duplicated.

## What to build

1. **New `parseUsage(usage)` in `tool-bubble.js`** — the natural home:
   it already hosts the shared `toolCall*` formatters and is loaded by
   both views. Returns `{prompt, completion, cached}` (numbers,
   non-numeric fields coerced/guarded the same way both call sites do
   today) or `null` when the input is missing/unusable. Match the
   *stricter* of the two current guard behaviours; note any difference
   between the two call sites' current handling in the completion
   comment.

2. **Adopt in `chat.js` `buildUsageReadout`**: parse via `parseUsage`,
   keep the cached suffix and hover title logic local.

3. **Adopt in `runs.js` `buildUsageMeta`**: parse via `parseUsage`,
   keep the ↑/↓ arrow formatting local.

4. **Tests**: add `parseUsage` cases to the tool-bubble test file
   (valid dict, missing fields, non-numeric values, null/undefined
   input). Existing chat/runs readout tests should pass unchanged —
   the rendered strings must not change.

## Constraints

- The rendered output of both readouts must be byte-identical to
  today's.
- Do not unify the rendered strings themselves — that was explicitly
  rejected in recon (different chrome per view).
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- One `parseUsage` in tool-bubble.js, tested; both readouts use it;
  rendered output unchanged; the suite is green.
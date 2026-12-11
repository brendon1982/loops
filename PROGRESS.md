# Progress — Goal H3: Shared parseUsage helper

## Done

1. **`parseUsage(usage)` added to `ralphman/static/js/tool-bubble.js`**
   (shared-helpers section, next to the `toolCall*` formatters).
   Returns `{prompt, completion, cached}` numbers or `null` for
   missing/non-object input or non-numeric/negative prompt/completion
   counts. `cached` comes from `prompt_tokens_details.cached_tokens`,
   defaulting to 0. The completion comment notes that both call sites
   guarded identically (chat's stricter-looking `details ? ... : 0`
   handling matches runs' absence of cached entirely; the numeric
   coercion behaviour is the same at both).

2. **`chat.js` `buildUsageReadout`** now parses via `parseUsage`; the
   cached suffix and hover title logic stay local. Rendered strings
   unchanged.

3. **`runs.js` `buildUsageMeta`** now parses via `parseUsage`; the
   ↑/↓ arrow formatting stays local. Rendered strings unchanged.

4. **Tests**: new `ralphman/tests/tool-bubble.test.js` (no dedicated
   tool-bubble test file existed) with 9 `parseUsage` cases: valid
   dict, cached details, missing details, numeric-string coercion,
   missing fields, non-numeric values, negative counts, null/undefined
   /non-object input. `load.js` exports `parseUsage`.

## Verification

- `node tool-bubble.test.js` — 9 passed
- `node chat.test.js` — 80 passed (unchanged)
- `node runs.test.js` — 31 passed (unchanged)
- `node run-all.js` — 17/17 files, RESULT: PASS
- `python run_tests.py` — RESULT: PASS (js: PASS)

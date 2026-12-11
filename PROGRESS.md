# Progress — Goal 68 (token usage in Runs view + pipeline step lines)

## Done — goal implemented and verified

### runs.js (Runs view)
- **Per-iteration tokens**: `openRun` stores the run detail's optional
  `iteration_tokens` map (number → total, or null) in state;
  `buildIterationItem` now renders "Iteration N" plus a `.meta
  .iteration-tokens` span showing `formatTokens(total) + " tokens"`.
  The span is hidden (empty text) when the value is NULL/absent — older
  runs degrade cleanly.
- **Per-message usage**: new `buildUsageMeta(event)` helper renders
  "↑ 12.4k / ↓ 512 tokens" (`.event-meta .event-usage`) inside the
  existing bubble head; attached in `buildEventBubble` (content bubbles)
  and, for tool-call-only assistant events, appended to the first
  collapsible bubble's head. Hidden when `usage` is null/absent or
  malformed. No new event kinds.
- Local `formatTokens` copied from chat.js (goal 49's compact k
  formatting; chat.js keeps its copy private).

### goals_api.read_run (presentation plumbing, no new endpoints)
- `read_run` now returns `iteration_tokens`: per-iteration totals summed
  from the exported assistant events' `usage.total_tokens` in the run's
  JSONL files. `None` per iteration when no usage was recorded (runs
  predating goals 63/65). No API contract change — additive field on the
  existing `/api/runs/<id>` response.

### board-pipeline.js (pipeline step lines)
- `stepMetaText` formats the real token total compactly via a local
  `formatTokens` (1234 → "1.2k", 800 → "800", 128000 → "128k"),
  consistent with the chat meter.

### Tests
- `runs.test.js`: +4 tests — iteration line shows tokens when present /
  hides when NULL; hides when the map is absent; assistant bubble shows
  usage when present / hides when null; usage on tool-call-only bubbles.
- `board-pipeline.test.js`: step line expectation updated to "1.2k
  tokens" (fixture 1200 → 1234) plus a sub-1000 raw case (800).
- `test_server.py`: +`ReadRunTokensTest` — read_run sums assistant
  usage per iteration and reports None when usage is null/absent.

### Verification
- `python run_tests.py`: PASS (66 python modules, 1433 tests, 0
  failures; js: PASS, 15/15 files).

## Notes
- The run→card linkage question from earlier iterations was resolved by
  summing usage from the run's own JSONL (the exported events already
  carry usage per goals 63/65) instead of the board API's card
  iterations endpoint — no run→card mapping needed.
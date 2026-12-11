# format.js — helper adoption findings

## Summary
format.js is the pure-formatting home of the refactor and is fully adopted
by its known consumers. No adoption opportunities here; one small
near-duplication lives *outside* it (goals.js `formatSize`) that argues
for keeping format.js as the place a future `formatBytes` would go.

## Opportunities
None in format.js itself.

- **Location**: (cross-module note) `goals.js` `formatSize` (~L89).
- **What it does now**: local byte formatter (`"512 B"` / `"1.5 KB"`),
  the same shape of job as `formatTokens` (compact human-readable size).
- **Helper that fits**: no existing helper covers bytes. If it is ever
  shared (runs.js token totals, feeder log sizes), it belongs in
  format.js as a new `formatBytes(bytes)` — mark "new helper needed"
  only when a second consumer appears.
- **Risk/effort**: trivial; single-file today, so leave it.

## Non-candidates
- `formatTokens`/`formatDurationSeconds`/`formatDate`/`truncate`/`metaLine`
  themselves: all pure, all already the single home; no further extraction
  warranted.
- `runs.js` `formatRunId` (~L99): looks like a date formatter but parses a
  run-folder id format, not epoch seconds — different semantics, keep local.

## Suggested goal slice
No slice needed for format.js. The `formatBytes` idea rides along with
whatever goal touches goals.js/runs.js token display (see INDEX.md).
# feeder.js — helper adoption findings

## Summary
Small module, already adopting `byId` and the `isAtBottom`/`scrollBottom`
stick-to-bottom pair in `appendLog`. One trivial leftover: a raw
`textContent = ""` clear. Effort: trivial.

## Opportunities
- **Location**: `clearLog` (~L86).
  **What it does now**: `el.logOutput.textContent = ""`.
  **Helper that fits**: `clear(el.logOutput)` — the log output is a
  `<pre>`/container; `clear()` removes children, equivalent here.
  (Alternatively keep `textContent = ""` — both are fine; the point is
  consistency, and `clear()` is the house style.)
  **Risk/effort**: trivial.

## Non-candidates
- `appendLog` (~L66): already uses `isAtBottom`/`scrollBottom` — done.
- `refreshStatus` classList toggles (~L24–26): status-badge styling,
  not `setHidden` (the badge stays visible, only its class changes).
- `start`/`stop` (~L34/L46): near-identical to each other but only
  ~8 lines each and semantically distinct API calls; a shared wrapper
  would churn.

## Suggested goal slice
Joins the dom.js consistency sweep (the first slice in INDEX.md) — optional,
one line.
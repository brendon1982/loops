# api.js — helper adoption findings

## Summary
Pure API client: fetch wrappers and URL building. No DOM, no
formatting, no state — nothing for the extracted helpers to touch.
Effort: none.

## Opportunities
None.

## Non-candidates
- `encodeURIComponent` URL assembly throughout: string building, not
  a helper match.
- Error throwing in `request` (~L14): the message surfaces via callers'
  `setMessage(err.message, "error")` — the display side already uses
  the board `setMessage` helper; api.js correctly stays display-free.

## Suggested goal slice
Nothing.
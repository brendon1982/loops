# events.js — helper adoption findings

## Summary
One real opportunity: the listener-registration loop is duplicated
verbatim between `connect()` and `connectChannel()`. Everything else
is stream plumbing with no helper overlap. Effort: trivial.

## Opportunities
- **Location**: `connect` (~L110–123) and `connectChannel` (~L162–181).
  **What it does now**: both create an EventSource, then run the same
  loop: `for (const eventType of <list>) source.addEventListener(eventType,
  (event) => { let payload = {}; try { payload = JSON.parse(event.data); }
  catch (_) {} dispatch(eventType, payload); });`
  **Helper that fits**: no existing helper — **new helper needed**, but
  a local one: `function wireEvents(source, eventTypes)` inside
  `createEventStream` that both call sites use. Not a dom.js/format.js
  candidate (EventSource-specific).
  **Risk/effort**: trivial; pure internal refactor, no external
  callers.

## Non-candidates
- `dispatch` (~L55) handler registry: bespoke pub/sub, no helper match.
- `refetchAttempt` retry loop (~L75): one-off retry policy; not worth
  generalizing.
- `attach`/`attachChannel` guards (~L141/L154): state-machine logic
  specific to the single-stream design.

## Suggested goal slice
Standalone trivial cleanup; could ride along with any small "misc
sweep" goal, or be skipped.
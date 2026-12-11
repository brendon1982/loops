# Goal 43: Goal dialog — iteration-aware Events tab

The goal dialog's Events tab renders one flat stream of every event in
the goal DB. Each event row already carries its `iteration` number
(the engine stamps it on everything it emits, and the UI label shows
"iter N · step M"), and the goal DB's `iterations` table holds a tidy
per-iteration summary (number, status, started/finished, steps) — but
nothing reads that table and the stream is not structured by iteration.

This goal restructures the Events tab around iterations, mirroring the
Runs view (`runs.js`): an iteration list on the left, the event stream
on the right filtered to the selected iteration.

Depends on Goal 40 (the iterations endpoint).

## Design

1. **Iteration rail**: a slim list at the top (or left, per available
   dialog width — prefer top for the existing dialog layout) of the
   goal's iterations from `GET /api/board/cards/<id>/iterations`,
   each entry showing: iteration number, status (from the table;
   `NULL` while running renders as "running"), duration
   (finished − started), and step count. Do not render tokens (the
   column is always NULL — the engine never records it).
2. **Selection**: an "All" entry plus one entry per iteration.
   Selecting filters the rendered event stream to rows whose
   `event.iteration` matches. Filtering is client-side over the
   already-fetched stream — no server-side filtering in this goal.
3. **Default selection**: the latest iteration (mirroring the Runs
   view's auto-open behaviour). "All" reproduces today's flat stream.
4. **Live updates**: SSE `card_event` appends carry `iteration`; apply
   the same filter when appending so a running loop's selected
   iteration updates live. Events outside the selection are dropped
   from the DOM but kept in the in-memory list so switching selection
   re-renders without a refetch.
5. **Re-render on selection change**: keep the full event list in
   module state (it already effectively is, via `renderEvents`);
   selection change re-renders from the filtered list. Preserve
   expansion state (`state.expandedSeqs`) across re-renders — it is
   already seq-keyed, so this works as-is.
6. Refresh the iteration rail when an `iteration_start`/`iteration_end`
   event arrives (or on the periodic board refresh) so a running loop's
   rail stays current.

## Scope

1. `ralphman/static/js/board.js`: restructure the Events tab section —
   iteration rail rendering, selection state, filtered rendering,
   live-append filtering.
2. `ralphman/static/js/api.js`: add the iterations endpoint call.
3. `ralphman/static/partials/view-board.html`: markup for the rail
   inside `#goal-events` (or a sibling container).
4. `ralphman/static/css/board.css`: rail styling consistent with the
   runs view's iteration list where sensible.

## Explicitly out of scope

- Server-side iteration filtering / paging of the events endpoint.
- Recording tokens in the iterations table (engine change, separate).
- The Goal tab (Goal 42) or History tab (Goal 44).

## Acceptance criteria

- Opening a goal's Events tab shows the iteration rail with one entry
  per iteration (status, duration, steps) and defaults to the latest
  iteration's events.
- "All" shows the full stream; switching selections re-renders
  instantly from cached events; tool-call expansion state survives.
- During a running loop, new events append to the selected iteration
  (or to "All") without a refetch, and the rail updates.
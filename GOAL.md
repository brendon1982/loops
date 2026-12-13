# Goal 23 — Fix goal dialog event pagination (only first 200 events shown)

## Problem

The goal dialog's Events tab silently drops all events beyond the first
200. For any goal whose loop produced more than 200 events, the dialog
shows a truncated history: later iterations appear empty or partially
filled, with no indication that data is missing.

Confirmed against goal `373b1d0629754b01a6796921fa821021` ("Review
test_coordinator_scheduling and identify the race"):

- The goal DB holds 432 events (seq 1-432): iteration 1 = seq 1-162,
  iteration 2 = seq 163-327, iteration 3 = seq 328-432.
- `GET /api/board/cards/<id>/events?after_seq=0` returns only 200
  events (seq 1-200) with `lastSeq: 200`.
- The UI therefore shows iteration 1 complete, iteration 2 truncated
  (38 of 165 events), and iteration 3 entirely missing.

## Root cause

The server endpoint is correctly paginated, but the client never pages:

1. `ralphman/board_api/cards.py` — `card_events(card_id, after_seq=0,
   limit=200)`: hard default cap of 200 events per request. Returns
   `lastSeq` so a client can page. This part is fine.
2. `ralphman/static/js/api.js` — `cardEvents(id, afterSeq)`: passes
   `after_seq` but never passes `limit`, so the server default of 200
   always applies.
3. `ralphman/static/js/board-goal-dialog.js` — the `open()` path does:
   ```js
   const data = await api.cardEvents(cardId, 0);
   renderEvents(data.events || []);
   ```
   One fetch from seq 0, render whatever comes back. No loop, no
   pagination. Events beyond seq 200 are silently dropped.
4. Live updates are fine: the SSE `card_event` subscription
   (`ralphman/static/js/board.js`, the `stream.subscribe("card_event", ...)`
   handler) calls `goalDialog.appendEvent(event)` for newly arriving
   events. But that only covers events that arrive while the dialog is
   open — it never backfills the historical gap.

The dedupe infrastructure already anticipates paging: `renderEvents`
seeds `state.seqTracker` with the replayed seqs and the comment notes
"the SSE channel and the paged replay can overlap." The initial-load
loop was simply never written.

## Fix

Make the goal dialog's initial load page through all events until the
server returns an empty page (or `lastSeq` stops advancing). For
example, in `board-goal-dialog.js` `open()`:

```js
let afterSeq = 0;
let allEvents = [];
for (;;) {
  const data = await api.cardEvents(cardId, afterSeq);
  const events = data.events || [];
  allEvents = allEvents.concat(events);
  if (events.length === 0 || data.lastSeq <= afterSeq) break;
  afterSeq = data.lastSeq;
}
renderEvents(allEvents);
```

Considerations:

- Guard against a pathological server that keeps returning the same
  `lastSeq` (the `data.lastSeq <= afterSeq` break above handles it).
- Keep the SSE `appendEvent` path as-is; the seq tracker dedupes any
  overlap between the paged replay and live events.
- Optionally add a `limit` parameter to `api.cardEvents` so the client
  can request larger pages, but paging must work correctly regardless
  of the server cap — do not rely on raising the cap alone.
- The same single-fetch pattern may exist in the pipeline transcript
  view (`ralphman/static/js/board-pipeline.js` / the
  `pipelineStepEvents` API call in `api.js`). Check whether the
  pipeline step transcript has the identical bug and fix it the same
  way if so — the server endpoint there
  (`ralphman/board_api/pipeline.py`) has the same `lastSeq` paging
  shape.

## Tests

- Add/extend a JS test (the `ralphman/tests/board-*.test.js` pattern)
  that mocks `api.cardEvents` to return two pages (e.g. 200 events with
  `lastSeq: 200`, then the remainder with `lastSeq: 432`) and asserts
  the dialog renders all 432 events.
- Assert the loop terminates when the server returns an empty page.
- If the pipeline transcript view is fixed too, cover it with the same
  two-page mock pattern.

## Constraints

- Client-side fix only; do not change the server's default limit
  (200 is a reasonable page size — the bug is the client ignoring
  pagination, not the cap being too small).
- Do not break the live SSE append path or the seq dedupe tracker.
- Run the JS test suite and the full Python suite before completing.

## Verification

- Open the goal dialog for goal `373b1d0629754b01a6796921fa821021`
  (or any goal with >200 events) and confirm all iterations render with
  their full event counts.
- Confirm a goal with fewer than 200 events still renders correctly
  (single page, no regression).
- Confirm live event streaming still appends correctly while the
  dialog is open.

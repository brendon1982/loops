# Goal 37 — Surface last-published timestamp on the health screen

## Objective

Make the "last received / last published at" information prominent on
the health screen. The aggregator already tracks `published_at` per
subsystem and the screen already renders a relative time ("3s ago"),
but it is small, muted, and easy to miss. Surface it clearly so an
operator can instantly see how fresh each subsystem's heartbeat is —
this is the primary signal for detecting a zombie (a subsystem whose
heartbeat has gone quiet).

## Current state

- The aggregator snapshot carries `published_at` (unix seconds) and a
  `stale` flag per subsystem (`ralphman/health/aggregator.py`).
- The health screen (`ralphman/static/js/health-view.js`) renders a
  relative time via `formatAgo()` in a small muted span
  (`.health-row-published`, `font-size: 0.75rem`, `color: var(--muted)`
  in `ralphman/static/css/lists.css:116`).
- A stale subsystem gets a "(stale)" suffix in warn color.

## What to improve

- Make the last-publish time **more prominent** — it should be one of
  the first things read per row, not a footnote. Options (pick what
  fits the existing layout):
  - Increase its size / weight so it reads at a glance.
  - Show **both** the relative time ("3s ago") and the absolute
    timestamp (e.g. "22:14:07") so the operator can correlate with
    other logs.
  - Show the **age against the staleness threshold** (e.g. "3s ago
    (threshold 120s)") so it is obvious how much headroom remains
    before the subsystem would be flagged wedged. The aggregator
    exposes `stale_threshold()` per subsystem — surface it if it is
    not already in the snapshot; if it is not, add it to the snapshot
    payload (small backend addition).
- Keep the stale flag visually distinct (it already is).
- Ensure a subsystem that has **never** published renders clearly
  ("never" — already handled by `formatAgo`, but verify it is
  prominent, not a tiny muted word).

## Scope boundaries

- Frontend-focused. The only backend change permitted is adding the
  staleness threshold to the snapshot payload if it is not already
  there (check `aggregator.py` `snapshot()` first).
- Do not change the aggregator's staleness logic or thresholds.
- Do not change the bus or publisher cadence.

## Tests

- Frontend tests (existing JS test pattern): the last-publish time
  renders prominently; absolute timestamp shown when available;
  threshold shown when available; "never" renders for a subsystem with
  no publish; stale flag still distinct.
- If the snapshot payload changes (threshold added), update the
  aggregator/endpoint tests.

## Constraints

- Follow existing screen conventions (load-once + refresh).
- No goal/file numbers in comments (AGENTS.md).
- Full suite must pass before completing.
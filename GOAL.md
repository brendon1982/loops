# Goal 38 — Health screen UX polish (layout)

## Objective

Fix the health screen's layout. The content is currently squished up
into the right-hand side of the screen and does not look good. Give it
a proper layout that uses the available width, reads cleanly, and
matches the visual quality of the other screens (events, runs, board).

## Current state

- The health screen is `ralphman/static/js/health-view.js`, styled by
  `ralphman/static/css/lists.css` (`.health-row-*` classes) and
  `ralphman/static/css/status.css` (`.health-verdict-badge`,
  `.status.*`).
- Each subsystem row carries: name, status badge, last-publish time,
  and an arbitrary key/value data payload rendered generically.
- The reported problem: content is squished to the right-hand side —
  the row layout is not using the screen width well.

## What to investigate and fix

- **Diagnose the squishing first**: inspect the row container and the
  data-payload layout. Likely causes:
  - The row uses a flex/grid layout that collapses the data column, or
    the data key/value list is in a narrow fixed-width column.
  - The row container is not stretching to the screen width (missing
    `width: 100%` / `flex: 1` / grid `1fr` on the right element).
  - The data payload is rendered in a narrow sidebar-style column
    instead of flowing across the available width.
- **Fix the layout** so:
  - The subsystem name, status, and last-publish time form a clear
    left-aligned header per row.
  - The arbitrary data payload uses the remaining width sensibly —
    e.g. a responsive grid of key/value pairs that wraps, or a
    multi-column layout on wide screens. It should not be a single
    narrow column hugging one edge.
  - The aggregate verdict banner at the top is well-positioned and
    readable.
- **Match the other screens' visual quality**: spacing, typography,
  and color usage should be consistent with the events/runs screens.
  Reuse existing CSS variables (`--muted`, `--ok`, `--warn`, etc.) and
  the existing status badge classes rather than inventing new ones.
- **Responsive**: the layout should degrade gracefully on narrower
  screens (the data grid should wrap, not overflow).

## Scope boundaries

- Frontend + CSS only. Do not change the endpoint, aggregator, bus, or
  publisher cadence.
- Do not change what data is rendered (the generic key/value
  iteration) — only how it is laid out.
- Keep the load-once + refresh behavior.

## Tests

- Frontend tests (existing JS test pattern): the row layout renders
  the expected structure (header + data region); the verdict banner
  renders; no regression in status color-coding or stale flag.
- If there is a visual/screenshot test harness, update it; otherwise
  rely on structural DOM assertions.

## Constraints

- Reuse existing CSS variables and status classes; no new dependencies.
- No goal/file numbers in comments (AGENTS.md).
- Full suite must pass before completing.
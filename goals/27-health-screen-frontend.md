# Goal 27 — Health screen (frontend)

## Objective

Build a health screen that surfaces the `/api/health` endpoint (goal
26) in the UI, following the existing screen pattern (the events view
is the closest precedent: load-once + manual refresh, no SSE needed).

## Design

### The screen

A new view (e.g. `ralphman/static/js/health-view.js`), wired into the
existing navigation/tab system the same way the events, runs, and board
screens are.

- **Table of subsystems**: one row per subsystem showing:
  - Subsystem name
  - Status (healthy / degraded / wedged — color-coded: green / amber /
    red)
  - Last publish time (relative, e.g. "3s ago", with the staleness flag
    surfaced — a stale subsystem should be visually distinct even if its
    last status was healthy)
  - The arbitrary `data` payload rendered **generically** — a
    key-value list per subsystem. The screen must not hardcode each
    subsystem's fields; it iterates whatever keys the endpoint returns
    (this is the payoff of the arbitrary-`data` design in goals 25/26).
- **Aggregate verdict** at the top (healthy / degraded / wedged) for
  quick triage.
- **Refresh**: a manual refresh button (matching the events view's
  pattern). Auto-refresh is optional — if added, keep it simple
  (poll every N seconds) rather than introducing SSE for this.

### Navigation

- Add the health screen to the nav/tab bar alongside the existing
  screens. Follow whatever registration mechanism the other screens
  use (check `static/js/` for how events-view / runs-view are wired).

## Scope boundaries

- **This goal is the frontend only.** It consumes the endpoint from
  goal 26; it does not modify the backend.
- If the endpoint returns an empty snapshot (no subsystems publishing
  yet), the screen should render gracefully ("no subsystems reporting")
  rather than erroring.

## Tests

- Frontend tests following the existing JS test pattern (check
  `static/js/` for the test harness — e.g. the board-feature-dialog
  tests).
- Test: renders a subsystem row with status + arbitrary data keys;
  renders the aggregate verdict; handles an empty snapshot; color-codes
  statuses.

## Constraints

- Follow the existing screen/view conventions (load-once + refresh,
  no new dependencies).
- No goal/file numbers in comments (AGENTS.md).
- Full suite must pass before completing (including any JS test
  runner the repo uses).
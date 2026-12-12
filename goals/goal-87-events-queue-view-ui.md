# Goal 87 — Events queue view: side-menu screen with two scroll windows

## Context

Add an "Events" screen to the side menu, **underneath Logs**, giving
visibility into the durable events queue and the dead-letter store
(goal 86 provides the API; goal 85 provides the dead-letter store).

The user's direction, verbatim in spirit:

- Two windows side by side, similar to the chat layout: **event queue
  on the left, dead-letter queue on the right**.
- Each window is a big scroll of messages.
- Data loads **once when the screen is opened**, plus a manual
  **Refresh** button. **No live subscriptions, no polling** — the
  volume makes live updates "a bit crazy".
- Because the queue can hold a lot of data, the scroll must be
  optimized the way the chat's is (lazy windowing, goal 67).

## What to do

### 1. Nav + partial

- `ralphman/static/partials/nav.html`: add
  `<button data-view="events">Events</button>` after the Logs button.
  Nav picks it up automatically via the registry convention
  (`nav.js` derives VIEWS from registered views) — no nav.js change.
- New partial `ralphman/static/partials/view-events.html` and a
  `<!-- partial: view-events.html -->` line in `index.html` (after
  view-logs). Structure: a panel header with an "Events" title and a
  Refresh button, then a two-column body — left panel "Event queue"
  with its scroll list, right panel "Dead letter" with its scroll
  list. Reuse the existing panel/item-list CSS classes where they fit;
  add minimal CSS for the side-by-side layout (check `css.test.js`
  conventions).

### 2. View module

- New `ralphman/static/js/events.js` following the registry
  convention: `registerView("events", createEventsModule, { viewId:
  "events-view", ... })` — no `main.js` change (see `registry.js`
  header and `runs.js`/`feeder.js` as precedents).
- On first show (and on Refresh): fetch `/api/events/queue` and
  `/api/events/dead-letter` (via `api.js`), render both lists.
- Row rendering: compact one-line-per-row summary — seq, channel,
  type, created (relative or absolute, matching existing format
  helpers in `format.js`), with the payload JSON expandable or
  truncated (keep it simple: a `<pre>`-style detail on click, or
  truncated text — pick one and document it). Dead-letter rows show
  consumer + error summary.
- Show the consumer cursors (from the queue endpoint) somewhere
  unobtrusive — e.g. a small line under the left panel header:
  "watch-dispatcher @ 61076, chat-consumer @ 61076, ...".

### 3. Optimized scroll

- Reuse the chat's lazy-windowing approach (goal 67): keep the full
  row set in memory, render only a window of rows into the DOM, and
  grow the window as the user scrolls (chat-window.js /
  chat-messages.js are the precedents). The queue view loads once, so
  this is scroll-up prepend / scroll-down append windowing over a
  static list — simpler than the chat's live case.
- If the chat window module is too chat-specific to reuse directly,
  extract the generic windowing logic into a small shared module
  rather than duplicating it; justify by cohesion, not line count.
- Cap the rendered window size with a named constant (mirror
  `CHAT_WINDOW_SIZE`).

### 4. Tests

- JS: `ralphman/tests/events.test.js` following the harness pattern
  (`harness.js` + `load.js`, see `nav.test.js`/`runs.test.js`):
  nav button exists and switches views; opening the view fetches both
  endpoints once; Refresh re-fetches; rows render; windowing renders
  only a bounded number of DOM nodes for a large row set; no
  subscription/polling is set up (assert no EventSource/interval use).
- Python: extend the static/index tests if the new partial changes
  assembly expectations (`test_server_static.py`).
- No existing test may be deleted or weakened.

## Constraints

- No SSE subscription and no polling for this view (explicit user
  requirement) — load-once + manual Refresh only.
- Keep JS files under the repo's size conventions; extract shared
  windowing rather than copy-paste.
- Do not modify the chat view's behavior when extracting shared
  windowing (pure refactor discipline for the extraction).

## Done when

- The side menu shows "Events" under "Logs"; the screen renders both
  queues side by side with bounded DOM windowing; Refresh reloads;
  no live subscriptions or polling exist in the module.
- JS and Python tests pass; full suite green.
- Commit with a concise message.

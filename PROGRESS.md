# Progress

## State

Goal achieved: RalphMan logs improved.

Acceptance criteria:
* Assistant events also show their details.
* Events are collapsible and start collapsed.

Changes this iteration:
* `ralphman/static/js/runs.js`:
  * `formatEventBody` for `assistant` events now includes the message
    content plus every tool call: `tool_call: <name>` followed by the
    pretty-printed JSON arguments (falls back to raw text if the
    arguments are not valid JSON).
  * `renderEvents` makes each event collapsible: every event `li` gets
    the `collapsed` class on render (starts collapsed), the event head
    shows a toggle glyph (▸ collapsed / ▾ expanded), and clicking the
    head toggles the `collapsed` class.
* `ralphman/static/css/components.css`:
  * `.event-head` is now clickable (cursor, no text selection).
  * New `.event-toggle` style.
  * `.event-list li.collapsed .event-body { display: none; }` hides the
    body while collapsed.
* `ralphman/tests/runs.test.js`: 3 new behavior-based tests:
  * assistant events render tool call name and pretty-printed arguments;
  * all events render collapsed by default;
  * clicking the event head expands and collapses the event.

Verification (run this iteration):
* `node ralphman/tests/run-all.js` -> 32/32 tests pass, 4/4 files pass
  (goals 11, feeder 6, nav 4, runs 11).

## Next

None - goal achieved.

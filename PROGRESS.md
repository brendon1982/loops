# Goal 87 — Events queue view: progress

## Done this iteration

- **Shared windowing extracted**: new `ralphman/static/js/window-list.js`
  (`createWindowListModule` — generic scroll-up prepend windowing over
  `state.allItems`/`state.renderedFrom`, injected container/builder/
  windowSize/margin). `chat-window.js` is now a thin adapter that binds
  the chat's el/state/builder and keeps `CHAT_WINDOW_SIZE` /
  `CHAT_PREPEND_MARGIN_PX` (pure refactor; chat behavior unchanged).
- **View module**: new `ralphman/static/js/events-view.js`
  (`createEventsViewModule`, registered as `registerView("events", ...)`
  with `viewId: "events-view"` and `onShow` load-once only — no
  intervals, no refresh-at-boot). Fetches `/api/events/queue` +
  `/api/events/dead-letter` via new `api.eventsQueue()` /
  `api.eventsDeadLetter()`; renders compact rows (seq, channel, type,
  `formatDate(created)`; dead-letter adds consumer + truncated error);
  payload JSON is truncated on the row and revealed by click (a hidden
  `<pre>` toggles). Consumer cursors line under the queue panel header.
  Both lists windowed with `EVENTS_WINDOW_SIZE = 100` /
  `EVENTS_PREPEND_MARGIN_PX = 600`.
  NOTE: `static/js/events.js` already exists (the SSE stream module), so
  the view module is `events-view.js` — a deliberate deviation from the
  goal's suggested filename.
- **Partial + nav**: new `static/partials/view-events.html` (two panels
  side by side: "Event queue" list + cursors line, "Dead letter" list,
  Refresh button `btn-refresh-events`); `<!-- partial: view-events.html
  -->` added to `index.html` after view-logs; Events button added after
  Logs in `nav.html`; script tags added to `foot.html`
  (`window-list.js` after `registry.js`, `events-view.js` after
  `runs.js`); same files added to `tests/load.js` (load order +
  `__exports`).
- **CSS**: `.events-view { grid-template-columns: 1fr 1fr; }` in
  `layout.css`; `.events-cursors`, `.events-row*` rules in `lists.css`.
- **Tests**: new `ralphman/tests/events-view.test.js` — 18 tests, all
  passing (nav button position/switching, registry metadata, load-once
  onShow, Refresh re-fetch, error/empty/degraded rendering, row content,
  payload toggle, cursors line, bounded windowing + prepend + re-window,
  source-level no-EventSource/setInterval/setTimeout assertion).
  `css.test.js` view-count expectation updated 6 → 7 (strengthened, not
  weakened).

## This iteration (continued)

- **chat.test.js crash FIXED**: window-list.js expected the full row set
  under `state.allItems`, but the chat state uses `state.allMessages`.
  Added an `itemsKey` dependency to `createWindowListModule` (chat passes
  `"allMessages"`, events passes `"allItems"`); chat-window.js updated.
  chat.test.js now 97/97 pass.
- **nav.test.js FIXED**: added `events: dom.getElementById("events-view")`
  to its views map; 11/11 pass.
- **main.test.js 1 failure (NOT yet fixed)**: "all six views register
  themselves with viewId and refresh" expects the registry names to equal
  `["board","chat","feeder","goals","logs","settings"]`; the new `events`
  registration makes it 7. Fix: update the expected array to include
  `"events"` (and the test title "six" → "seven") — an adaptation to the
  new view, not a weakening.
- **events-view.test.js 2 failures (IN PROGRESS)**: the two scroll-up
  prepend tests expect 200 rows after a prepend but get 100. Root cause
  found: the harness's `FakeElement.appendChild` did NOT move
  DocumentFragment children (only `insertBefore` did), so window-list's
  fragment-based prepend inserted an empty fragment. Added the fragment
  branch to `appendChild` in harness.js — but the FIRST attempt compared
  `child.tagName === "#fragment"` while FakeElement uppercases tagName
  (`#FRAGMENT`); corrected to `"#FRAGMENT"`, yet the last run STILL shows
  16 passed / 2 failed. The debug repro (after the fix) was not re-run —
  next iteration must re-run the repro script and the test to see whether
  the fix took effect or something else (e.g. `clear()` resetting
  scrollHeight, or the rAF stand-in timing) still blocks the prepend.
  Note: chat.test.js stayed 97/97 after the harness change.
- **Full JS suite**: `node tests/run-all.js` last showed 16/19 files
  passing; failures were events-view.test.js (2 tests), main.test.js
  (1 test), and one settings-related test ("re-fetches settings when the
  user navigates back to the view", same toggleAttribute error as nav —
  likely its own hardcoded views map missing `events`; check
  tests/settings or wherever that test lives, probably main.test.js's
  boot or a settings test file).

## This iteration (continued 2)

- **events-view.test.js prepend failures FIXED**: root cause was NOT the
  harness — `events-view.js` never passed `itemsKey` to
  `createWindowListModule`, so `allItems()` returned `[]` and prepends
  were empty. Added `itemsKey: "allItems"` to both window module
  constructions. 18/18 pass.
- **main.test.js FIXED**: title "six" → "seven" and expected names now
  include `"events"`. Then hit a second failure: the test requires every
  registration to have a `meta.refresh` function. Added a guarded
  `refresh: (mod) => { if (!mod.state.loaded) mod.refresh(); }` to the
  events registration (same load-once guard as onShow, so no double
  fetch at boot). Updated the events-view.test.js registry-metadata test
  accordingly (refresh is now a function; intervals still undefined).
  main.test.js 6/6, events-view.test.js 18/18.
- **settings.test.js FIXED**: added `events: dom.getElementById("events-view")`
  to its hardcoded views map. 67/67 pass.
- **Full JS suite GREEN**: `node ralphman/tests/run-all.js` → 19/19 files
  passed, 0 failures.
- **Python suite**: `python -m unittest discover -s tests` → 894 tests,
  2 failures: `test_coordinator_recovery.PipelineEventPublishTest.test_sink_events_publish_on_feature_and_board_channels`
  and `test_sse.SSEHandlerTest.test_chat_connection_receives_no_board_events`.
  Verified PRE-EXISTING via `git stash -u` + full run on clean HEAD: the
  same two fail there (plus a third flaky one, dispatcher drain). Both
  pass in isolation; they are cross-test pollution in the event-bus
  tests, unrelated to goal 87 (frontend-only changes). Goal 90 in the
  goals folder is about isolating test logging — likely related.
- **test_server_static.py**: passes under discover (the standalone
  `python -m unittest tests.test_server_static` import error is a
  sys.path quirk of running it directly, not a real failure). The new
  partial needs no change there — discover run shows no static failures.

## Final verification (this iteration)

- JS suite re-run: `node ralphman/tests/run-all.js` → 19/19 files
  passed, 0 failures.
- Python suite re-run: `python -m unittest discover -s ralphman/tests`
  → 894 tests, exactly the two known pre-existing failures
  (`test_coordinator_recovery.PipelineEventPublishTest.test_sink_events_publish_on_feature_and_board_channels`,
  `test_sse.SSEHandlerTest.test_chat_connection_receives_no_board_events`),
  both previously verified to fail on clean HEAD (cross-test pollution,
  unrelated to goal 87's frontend-only changes).
- Note: `python -m unittest discover -s tests` (top-level) only covers
  the 295 loop-harness tests; the ralphman suite lives under
  `ralphman/tests`.

## Status: COMPLETE

Goal 87 fully achieved and verified. Committed with message
"Goal 87: Events screen with windowed queue + dead-letter views".
The untracked `goals/goal-90-*.md` file was deliberately left out of
the commit (not part of goal 87).

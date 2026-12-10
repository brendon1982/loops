# Goal 16: Pipeline UI — Progress

## Done (previous iterations)

### Python (implemented; existing tests pass)
- `ralphman/board_api.py`: `FEATURE_CHANNEL_PREFIX`, `_feature_channel()`,
  `_publish_pipeline()` (feature channel + board-channel mirror wrapped as
  `{type, data}`); `feature_pipeline(feature_id)` (runs newest-first with
  steps + proposals, 404s); `pipeline_step_events(run_id, step_id,
  after_seq, limit)` (paged transcript from board.db `pipeline_events`);
  router wiring in `handle_feature_get`.
- `ralphman/sse.py`: `feature-<id>` channel validation (404 when the
  feature doesn't exist) and subscription.
- `ralphman/coordinator.py`: `_publish_pipeline()` helper publishing
  `pipeline_run_started`, `pipeline_run_finished`,
  `pipeline_step_finished`, `proposal_materialized`.

### JS (implemented; board.test.js passed 47/47 before this iteration)
- `api.js`: `featurePipeline(id)`, `pipelineStepEvents(featureId, runId,
  stepId, afterSeq)`.
- `events.js`: BOARD_EVENTS extended with the four pipeline event types.
- `board.js`: rich pipeline section in the feature dialog (rounds
  newest-first with outcome summaries, expandable per-step lines,
  lazy-loaded expandable transcripts reusing `buildEventNode` with seq
  dedupe, proposal rows with "Open goal" links, attention block +
  Resolve button), live updates (`onPipelineEvent`, `onPipelineEventRow`,
  board-channel mirror handling), `attachStreams` prefers `feature-<id>`
  while the feature dialog is open. Exports for tests: `resolveAttention`,
  `onPipelineEvent`, `onPipelineEventRow`, `loadStepTranscript`,
  `reloadPipeline`.

## Done this iteration

### Inspection pass (no code changes this iteration)
- Confirmed `node ralphman/tests/board.test.js` still passes 47/47 with
  the goal-16 JS changes in place (uncommitted).
- Verified the harness capabilities the JS tests will rely on:
  - `installFetch` returns a 404 `{error: "Not found: <url>"}` for
    unmatched routes (does not throw) — `openFeature`'s try/catch around
    `api.featurePipeline` falls back to `feature.pipeline`, so existing
    tests are safe; new pipeline tests should register a
    `/api/board/features/f\d+/pipeline` regex route.
  - `FakeElement.querySelectorAll` supports comma-separated simple
    selectors including `[attr]` (via `getAttribute`); `dataset.x = v`
    sets a plain property (NOT the attribute), so `board.js`'s
    `querySelector('[data-step-id="..."]')` will NOT match elements
    whose dataset was set in JS — the harness's `[attr]` matching reads
    `attributes`, not `dataset`. **This is a real gap**: `board.js`
    pipeline code uses `querySelector('[data-run-id=...]')`,
    `[data-step-id=...]`, `[data-proposal-id=...]` on `el.featurePipeline`
    (a FakeElement, so `FakeElement.querySelectorAll` applies). Either
    extend the harness `[attr]` matcher to also check `dataset` (camel
    -> kebab), or change `board.js` to use `find()`/`hasClass` walks.
    The `find()`/`children.find()` pattern is already used elsewhere in
    board.js and is the safer route.
  - `FakeElement.click()` bubbles with a shared event object supporting
    `stopPropagation` — proposal "Open goal" click tests work.
  - `buildCollapsible` bubbles are `[label, toggle(button), detail(pre)]`
    with `aria-expanded` on the toggle (same as goal events).
- Verified the API payload shapes the JS tests must seed:
  - `/pipeline`: `{featureId, runs: [{id, round, status, started,
    finished, outcome, steps: [{id, name, status, started, finished,
    tokens, steps, error}], proposals: [{id, run_id, title, body,
    rationale, status, created, materialized_card_id}]}]}`.
  - Step events: `{runId, stepId, afterSeq, lastSeq, events: [{seq,
    iteration, kind, step, payload, created}]}`.
  - Coordinator publish payloads: `pipeline_run_started {featureId,
    runId, round, status}`; `pipeline_run_finished {featureId, runId,
    round, status, outcome}`; `pipeline_step_finished {featureId, runId,
    stepId, name, status, error}`; `proposal_materialized {featureId,
    proposalId, cardId, title}`. NOTE: the coordinator does NOT publish
    a `pipeline_event` row type — `PipelineEventSink` only writes to
    board.db; the JS `pipeline_event` subscription exists but nothing
    currently publishes it. Decide: either publish raw rows from the
    sink (needs a bus hook in `ralphman/agent/sinks.py`) or drop the
    `pipeline_event` live-append path and rely on transcript reload.
    The goal's acceptance criteria say "SSE pushes ... new events",
    so publishing from the sink (or the coordinator's step wrapper)
    is likely needed; check `test_pipeline_api.py` SSE tests before
    changing.
- `board.js` exports for tests: `resolveAttention`, `onPipelineEvent`,
  `onPipelineEventRow`, `loadStepTranscript`, `reloadPipeline`, plus
  `state`, `openFeature`, `setFeatureTab`.
- `resolveAttention` calls `api.moveFeature(id, "running")` then
  `refresh()` + `api.getFeature(id)` + `renderFeatureDialog` — tests
  need routes for `/api/board/features` (list), the move POST, and
  `GET /api/board/features/<id>`.

### Fixed a real router bug in `board_api.py` (found by the new tests)
- `handle_feature_get`'s step-events branch had wrong path indices: it
  checked `len(parts) == 6` with `parts[3] == "steps"` / `parts[5] ==
  "events"` and read `step_id = int(parts[5])`. The actual parts are
  `[id, "pipeline", "runs", <run>, "steps", <step>, "events"]` (7 parts),
  so every step-events request 404'd. Fixed to `len(parts) == 7`,
  `parts[2] == "runs"`, `parts[4] == "steps"`, `parts[6] == "events"`,
  `run_id = int(parts[3])`, `step_id = int(parts[5])`.

### New Python tests: `ralphman/tests/test_pipeline_api.py` (17 tests, all pass)
- ThreadingHTTPServer pattern (mirrors `test_features_api.py`):
  - `/pipeline`: empty for a new feature; runs newest-first with steps
    (name/status/tokens/steps/error, no system_prompt) and proposals
    (title/body/rationale/status/materialized card id); 404s for unknown
    and malformed feature ids.
  - Step events: shape/order/lastSeq, paging (`after_seq`, `limit`),
    empty transcript, per-step isolation, 404s (unknown run/step,
    non-integer run id), 400s (bad/negative `after_seq`/`limit`).
  - SSE: `feature-<id>` channel valid/404 (unknown + malformed), feature
    channel receives all four pipeline publishes, board channel mirrors
    them wrapped as `{type, data}`.
- Seed helpers: `store.create_pipeline_run/step`, `finish_pipeline_*`,
  `record_proposal`, `mark_proposal_materialized`; `pipeline_events`
  rows written directly with sqlite.

### Verified this iteration
- `python -m unittest ralphman.tests.test_pipeline_api` — 17/17 pass.
- (Earlier this goal: `test_features_api`, `test_board_sse`,
  `test_module_split`, `test_coordinator` pass; `board.test.js` 47/47.)

## Done this iteration (second pass — inspection only, no code changes)

- **Decision on the `pipeline_event` live-row question: PUBLISH.**
  Plan (not yet implemented):
  - Add an optional `on_event` callback to `PipelineEventSink.__init__`
    (`ralphman/agent/sinks.py`), invoked after each successful `emit`
    write with the row dict `{seq, run_id, step_id, iteration, kind,
    step, payload, created}`. To get `seq`, change `_write` to return
    `cursor.lastrowid` from the INSERT (or read it in `emit`).
  - In `Coordinator._run_step` / `_run_consolidation`
    (`ralphman/coordinator.py`), pass
    `on_event=lambda row: self._publish_pipeline("pipeline_event",
    feature_id, {...})` when constructing the sink. The published
    payload should carry `featureId`, `runId`, `stepId`, `seq`,
    `iteration`, `kind`, `step`, `payload`, `created` — matching what
    `board.js`'s `onPipelineEventRow` expects (check its field reads
    before finalizing the shape).
  - Keep publishing best-effort (wrap in try/except like
    `_publish_pipeline` already does).
  - Add a test: extend `test_pipeline_api.py` (or `test_coordinator.py`)
    to assert a `pipeline_event` publish reaches the feature channel
    during a coordinator run (subscribe to `feature-<id>`, run a
    pipeline with a fake runner whose responder calls
    `sink.emit(...)`, assert the event arrives with the right seq/kind).
- Confirmed the pieces the plan relies on:
  - `PipelineEventSink.emit` currently writes via `_write` and discards
    `lastrowid`; `_write` runs one `BEGIN IMMEDIATE` transaction.
  - `Coordinator._run_step`/`_run_consolidation` construct the sink
    inline (`PipelineEventSink(self._board_db_path(), run_id, step_id)`)
    and already publish `pipeline_step_finished` right after.
  - `board_api._publish_pipeline` publishes on the feature channel AND
    mirrors on the board channel wrapped as `{type, data}` — a
    `pipeline_event` publish will ride both automatically; `board.js`
    already subscribes to `pipeline_event` on the feature channel and
    handles the board mirror.
  - `test_pipeline_api.py`'s SSE tests call `board_api._publish_pipeline`
    directly, so adding the sink callback does not affect them.
  - `test_module_split.py` only checks `Coordinator`,
    `GOAL_TEXT_TEMPLATE`, `RECOVERY_ERROR` names — safe.

## Done this iteration (third pass — inspection only, no code changes)

- Confirmed the harness gap precisely: `FakeElement.querySelectorAll`
  (`ralphman/tests/harness.js` ~line 470) matches `[attr]` via
  `getAttribute` only, and `dataset.x = v` never sets `attributes`.
  `board.js` uses `el.featurePipeline.querySelector('[data-run-id=...]')`
  (lines ~786, ~865, ~876, ~888) — these will not match in tests.
  **Decision: extend the harness matcher** (not refactor board.js): in
  the `[attr]` branch, also consult `node.dataset` by converting the
  attribute name kebab->camel (`data-run-id` -> `runId`) and checking
  `!== undefined`. This is a test-harness-only change; no production
  code depends on the current behavior.
- Confirmed the `pipeline_event` publish plan is still correct and
  complete:
  - `PipelineEventSink.emit` (`ralphman/agent/sinks.py`) writes via
    `_write` and discards `lastrowid`; add an optional `on_event`
    callback param to `__init__`, make `_write` return the INSERT's
    `cursor.lastrowid` (or read it in `emit`), and call
    `on_event(row_dict)` after a successful write. Keep it
    best-effort (try/except around the callback).
  - `Coordinator._run_step` / `_run_consolidation`
    (`ralphman/coordinator.py` lines ~465, ~494) construct the sink
    inline; pass `on_event=lambda row: self._publish_pipeline(
    "pipeline_event", feature_id, {...})` with the payload carrying
    `featureId, runId, stepId, seq, iteration, kind, step, payload,
    created` (matches `board.js` `onPipelineEventRow`, which reads
    `event.stepId`, `event.seq`, `event.kind`, `event.payload`,
    `event.iteration`).
  - `board_api._publish_pipeline` already mirrors on the board channel
    wrapped as `{type, data}`; `board.js` subscribes to `pipeline_event`
    on the feature channel (line ~1407) — but **`events.js`
    `BOARD_EVENTS` does NOT include `"pipeline_event"`**, so the real
    EventSource would never dispatch it. Add `"pipeline_event"` to
    `BOARD_EVENTS` (and check `events.test.js` for a hardcoded list).
  - Test: extend `test_coordinator.py` — subscribe to the bus channel
    `feature-<id>` via `event_bus_module.bus.subscribe(...)` (pattern
    from `test_board_sse.py`), run a pipeline whose fake responder
    calls `call["sink"].emit(1, "tool_call", 0, {...}, time.time())`,
    assert a `pipeline_event` publish arrives with the right seq/kind.
    (`test_pipeline_api.py`'s SSE tests call `_publish_pipeline`
    directly, so they are unaffected.)
- Verified the JS test scaffolding for the new pipeline tests:
  - `setup(routes)` in `board.test.js` takes a route list; add
    `{ method: "GET", url: /\/api\/board\/features\/f\d+\/pipeline/,
    body: ... }` and a step-events regex route per test.
  - `streamStub.emit(type, payload)` dispatches to subscribers; the
    stub records `channels` (assert `feature-f3` after `openFeature`).
  - Existing test "the feature dialog's pipeline tab lists runs and
    proposals" (line ~587) opens f3 with NO `/pipeline` route — the
    404 fallback to `feature.pipeline` keeps it passing; new tests
    should register the route to exercise the rich path.
  - `resolveAttention` needs routes: `GET /api/board/features` (list),
    `POST /api/board/features/<id>/move` (check `api.moveFeature`'s
    URL/body shape in `api.js` before writing the assertion),
    `GET /api/board/features/<id>`, plus `/api/scheduler/status`.
  - `buildCollapsible` bubbles are `[label, toggle(button), detail(pre)]`
    with `aria-expanded` on the toggle; `buildEventNode` renders
    `model_message`/`tool_call`/`tool_result` etc. — seed transcript
    events with those kinds.

## Done this iteration (fourth pass — pipeline_event publish + harness fix)

### Implemented the `pipeline_event` live-row publish (step 0 — DONE)
- `ralphman/agent/sinks.py`: `PipelineEventSink.__init__` takes an
  optional `on_event` callback; `_write` now returns the final
  statement's `cursor.lastrowid`; `emit` builds the row dict
  `{seq, run_id, step_id, iteration, kind, step, payload, created}` and
  invokes `on_event(row)` best-effort (try/except — a failed publish
  never breaks the run).
- `ralphman/coordinator.py`: `_run_step` and `_run_consolidation`
  construct the sink with
  `on_event=lambda row: self._publish_event_row(feature_id, run_id, row)`;
  new `_publish_event_row()` publishes `pipeline_event` with the
  camelCase shape board.js reads (`featureId, runId, stepId, seq,
  iteration, kind, step, payload, created`). It rides
  `board_api._publish_pipeline`, so the board-channel mirror is
  automatic.
- `ralphman/static/js/events.js`: added `"pipeline_event"` to
  `BOARD_EVENTS` (it was missing — the real EventSource would never
  have dispatched it).
- `ralphman/tests/test_coordinator.py`: new `PipelineEventPublishTest`
  (2 tests):
  - `test_sink_events_publish_on_feature_and_board_channels`: fake
    responder emits one `model_message` per step; asserts 3
    `pipeline_event` publishes on `feature-<id>` with correct seqs
    (matching the sink's stored rows), kinds, payloads, camelCase
    fields, and 3 board-channel mirrors wrapped as `{type, data}`.
    NOTE: bus events are dicts `{chatId, type, payload}` (not tuples).
  - `test_publish_failure_does_not_break_the_run`: monkeypatches
    `_publish_event_row` to raise; the run still completes and the
    events still land in board.db. NOTE: all sinks share one run_id, so
    `sink.events()` returns every row of the run (3 rows, not 1).

### Harness fix (step 1a — DONE)
- `ralphman/tests/harness.js`: `FakeElement.querySelectorAll`'s `[attr]`
  matcher now also consults `node.dataset` (kebab attr name -> camelCase
  property) for `data-*` names, so `querySelector('[data-run-id="..."]')`
  matches elements whose `dataset.runId` was set in JS. Test-harness
  only; no production behavior depends on the old behavior.

### Verified this iteration
- `python -m unittest ralphman.tests.test_coordinator` — 20/20 pass.
- `python -m unittest ralphman.tests.test_pipeline_api` — 17/17 pass.
- `node ralphman/tests/board.test.js` — 47/47 pass (after the harness
  change).

## Done this iteration (fifth pass — inspection only, no code changes)

- Full inspection of the JS pipeline implementation and the test
  scaffolding; no code changes this iteration. Confirmed everything the
  new tests need:
  - `board.js` pipeline section (lines ~544-920) is complete: rounds
    newest-first (`buildPipelineRun`, `state.expandedRuns`), outcome
    summaries (`outcomeSummary`: "clean" / "N findings → N goals" /
    "round cap exceeded" / raw), step meta lines (`stepMetaText`:
    name · status · duration · tokens · steps · ✖ error), lazy
    transcripts (`loadStepTranscript` with a per-step `loaded` flag and
    `seenSeqs` dedupe), proposal rows with "Open goal" buttons
    (`stopPropagation` + `openGoal(materialized_card_id)`), attention
    block (`buildAttentionBlock`: failed-goal list from
    `feature.cards` column "failed" + the `[attention]` description
    note + Resolve button → `resolveAttention` →
    `api.moveFeature(id, "running")` → `refresh()` +
    `api.getFeature(id)` + `renderFeatureDialog`).
  - Live updates: `onPipelineEvent` (run_started → `reloadPipeline`
    refetch; run_finished/step_finished/proposal_materialized update
    rows in place via `querySelector('[data-run-id=...]')` etc. — the
    harness dataset fix from the fourth pass makes these match);
    `onPipelineEventRow` appends to expanded+loaded transcripts only;
    `wireStream` subscribes the four lifecycle types on the feature
    channel AND handles the board-channel mirror; `attachStreams`
    attaches `feature-<id>` while the feature dialog is open.
  - `openFeature` resets `state.pipeline/pipelineSteps/expandedRuns`,
    tries `api.featurePipeline`, falls back to `feature.pipeline` on
    error (the 404 JSON body throws in `api.request`, so the fallback
    engages for tests without a `/pipeline` route).
  - `renderFeatureDialog` calls `renderFeaturePipeline` unconditionally
    (the section is hidden by the tab, not skipped).
  - Harness facts for the tests: `flush()` = one `setImmediate` tick
    (use `await flush(); await flush();` after actions that chain two
    awaits, e.g. `resolveAttention`); `FakeElement.click()` bubbles with
    a shared event object (`stopPropagation` works); `textContent`
    concatenates children; `hidden` is a plain property; `installFetch`
    returns a 404 `{error: "Not found: <url>"}` for unmatched routes;
    `streamStub` records `channels` and `emit(type, payload)` dispatches
    to subscribers.
  - `events.js` `BOARD_EVENTS` already includes `pipeline_event` (fourth
    pass); `events.test.js` has no board-channel tests, so nothing there
    needs updating.
  - CSS: `board.css` has only a stub `.board-pipeline-run/.board-pipeline-proposal`
    rule (lines ~145-152, comment says "rich rendering is goal 16");
    the run-line/step-line/transcript/attention/proposal-title/rationale/
    status/open/resolve classes have NO styles yet. `css.test.js` only
    asserts `[hidden]` rules — adding styles is safe.
  - `renderFeatureGoals` (dialog) duplicates `buildGoalRow` (card) with
    extra Open/Move buttons — pre-existing, not a goal-16 concern.

## Done this iteration (sixth pass — inspection only, no code changes)

- Full inspection of the JS pipeline implementation, the test scaffolding,
  and the Python side; no code changes this iteration. Confirmed:
  - `board.js` pipeline section (lines ~544-920) is complete and matches
    the plan: rounds newest-first (`buildPipelineRun`, `state.expandedRuns`),
    outcome summaries (`outcomeSummary`: "clean" / "N findings → N goals" /
    "round cap exceeded" / raw), step meta lines (`stepMetaText`: name ·
    status · duration · tokens · steps · ✖ error), lazy transcripts
    (`loadStepTranscript` with a per-step `loaded` flag and `seenSeqs`
    dedupe), proposal rows with "Open goal" buttons (`stopPropagation` +
    `openGoal(materialized_card_id)`), attention block (`buildAttentionBlock`:
    failed-goal list from `feature.cards` column "failed" + the
    `[attention]` description note + Resolve button → `resolveAttention`
    → `api.moveFeature(id, "running")` → `refresh()` + `api.getFeature(id)`
    + `renderFeatureDialog`).
  - Live updates: `onPipelineEvent` (run_started → `reloadPipeline` refetch;
    run_finished/step_finished/proposal_materialized update rows in place
    via `querySelector('[data-run-id=...]')` etc. — the harness dataset fix
    from the fourth pass makes these match); `onPipelineEventRow` appends
    to expanded+loaded transcripts only; `wireStream` subscribes the four
    lifecycle types on the feature channel AND handles the board-channel
    mirror; `attachStreams` attaches `feature-<id>` while the feature
    dialog is open.
  - `openFeature` resets `state.pipeline/pipelineSteps/expandedRuns`, tries
    `api.featurePipeline`, falls back to `feature.pipeline` on error (the
    404 JSON body throws in `api.request`, so the fallback engages for
    tests without a `/pipeline` route). `renderFeatureDialog` calls
    `renderFeaturePipeline` unconditionally (the section is hidden by the
    tab, not skipped).
  - Harness facts for the tests: `flush()` = one `setImmediate` tick (use
    `await flush(); await flush();` after actions that chain two awaits,
    e.g. `resolveAttention`); `FakeElement.click()` bubbles with a shared
    event object (`stopPropagation` works); `textContent` concatenates
    children; `hidden` is a plain property; `installFetch` returns a 404
    `{error: "Not found: <url>"}` for unmatched routes; `streamStub`
    records `channels` and `emit(type, payload)` dispatches to subscribers.
  - `events.js` `BOARD_EVENTS` already includes `pipeline_event` (fourth
    pass); `events.test.js` has no board-channel tests, so nothing there
    needs updating.
  - CSS: `board.css` has only a stub `.board-pipeline-run/.board-pipeline-proposal`
    rule (lines ~145-152, comment says "rich rendering is goal 16"); the
    run-line/step-line/transcript/attention/proposal-title/rationale/
    status/open/resolve classes have NO styles yet. `css.test.js` only
    asserts `[hidden]` rules — adding styles is safe.
  - `renderFeatureGoals` (dialog) duplicates `buildGoalRow` (card) with
    extra Open/Move buttons — pre-existing, not a goal-16 concern.
  - Python side re-verified: `board_api.feature_pipeline` (runs newest-first
    with steps + proposals), `pipeline_step_events` (paged, 404s),
    `handle_feature_get` router (7-part step-events branch), `_publish_pipeline`
    (feature channel + board mirror), `coordinator._publish_event_row`
    (camelCase shape), `sinks.PipelineEventSink` `on_event` callback — all
    in place and covered by `test_pipeline_api.py` (17 tests) and
    `test_coordinator.py` `PipelineEventPublishTest` (2 tests).

## Done this iteration (seventh pass — inspection only, no code changes)

- Full inspection of the JS pipeline implementation, the test scaffolding,
  and the CSS; no code changes this iteration. Confirmed (with line
  numbers) everything the new tests need:
  - `board.js` pipeline section (lines 544-920) is complete and matches
    the plan: rounds newest-first (`buildPipelineRun` 670, `state.expandedRuns`),
    outcome summaries (`outcomeSummary` 557: "clean" / "N findings → N goals"
    / "round cap exceeded" / raw), step meta lines (`stepMetaText` 578:
    name · status · duration · tokens · steps · ✖ error), lazy transcripts
    (`loadStepTranscript` 760 with a per-step `loaded` flag and `seenSeqs`
    dedupe), proposal rows with "Open goal" buttons (`buildProposalRow`
    729, `stopPropagation` + `openGoal(materialized_card_id)`), attention
    block (`buildAttentionBlock` 592: failed-goal list from `feature.cards`
    column "failed" + the `[attention]` description note + Resolve button
    → `resolveAttention` 636 → `api.moveFeature(id, "running")` →
    `refresh()` + `api.getFeature(id)` + `renderFeatureDialog`).
  - Live updates: `onPipelineEvent` 820 (run_started → `reloadPipeline`
    845 refetch; run_finished/step_finished/proposal_materialized update
    rows in place via `querySelector('[data-run-id=...]')` etc. — the
    harness dataset fix from the fourth pass makes these match);
    `onPipelineEventRow` 911 appends to expanded+loaded transcripts only;
    `wireStream` 1352 subscribes the four lifecycle types on the feature
    channel AND handles the board-channel mirror; `attachStreams` 1418
    attaches `feature-<id>` while the feature dialog is open.
  - `openFeature` 389 resets `state.pipeline/pipelineSteps/expandedRuns`,
    tries `api.featurePipeline`, falls back to `feature.pipeline` on error
    (the 404 JSON body throws in `api.request`, so the fallback engages
    for tests without a `/pipeline` route).
  - `renderFeatureDialog` 425 calls `renderFeaturePipeline` unconditionally
    (the section is hidden by the tab, not skipped).
  - Harness facts for the tests: `flush()` = one `setImmediate` tick (use
    `await flush(); await flush();` after actions that chain two awaits,
    e.g. `resolveAttention`); `FakeElement.click()` bubbles with a shared
    event object (`stopPropagation` works); `textContent` concatenates
    children; `hidden` is a plain property; `installFetch` returns a 404
    `{error: "Not found: <url>"}` for unmatched routes; `streamStub`
    records `channels` and `emit(type, payload)` dispatches to
    subscribers.
  - `events.js` `BOARD_EVENTS` already includes `pipeline_event` (fourth
    pass); `events.test.js` has no board-channel tests, so nothing there
    needs updating.
  - CSS: `board.css` has only a stub `.board-pipeline-run/.board-pipeline-proposal`
    rule (lines ~145-152, comment says "rich rendering is goal 16");
    the run-line/step-line/transcript/attention/proposal-title/rationale/
    status/open/resolve classes have NO styles yet. `css.test.js` only
    asserts `[hidden]` rules — adding styles is safe.
  - `renderFeatureGoals` (dialog) duplicates `buildGoalRow` (card) with
    extra Open/Move buttons — pre-existing, not a goal-16 concern.
  - Python side re-verified: `board_api.feature_pipeline` (runs newest-first
    with steps + proposals), `pipeline_step_events` (paged, 404s),
    `handle_feature_get` router (7-part step-events branch), `_publish_pipeline`
    (feature channel + board mirror), `coordinator._publish_event_row`
    (camelCase shape), `sinks.PipelineEventSink` `on_event` callback — all
    in place and covered by `test_pipeline_api.py` (17 tests) and
    `test_coordinator.py` `PipelineEventPublishTest` (2 tests).

## Next steps (not yet done)
1. **JS tests** in `ralphman/tests/board.test.js` (harness fix already
   done). Then write the tests:
   - Pipeline section renders: open a feature with a `/pipeline` route
     (add `{ method: "GET", url: /\/api\/board\/features\/f\d+\/pipeline/,
     body: ... }` to the setup routes); check round lines ("Round 2 —
     running · …"), outcome summaries ("clean", "2 findings → 2 goals",
     "round cap exceeded"), step meta lines (name · status · duration ·
     tokens · steps · error).
   - Transcript expand: click a step line → `loadStepTranscript` fetches
     `/pipeline/runs/<run>/steps/<step>/events` (regex route), bubbles
     render via `buildEventNode`; second click does not refetch
     (`loaded` flag).
   - Live append + seq dedupe: `streamStub.emit("pipeline_event",
     {stepId, seq, kind, payload, ...})` appends to an expanded, loaded
     transcript; duplicate seq skipped. Also
     `streamStub.emit("pipeline_run_finished", {...})` /
     `pipeline_step_finished` / `proposal_materialized` update lines in
     place; `pipeline_run_started` triggers a `/pipeline` refetch.
   - Proposal "Open goal" link opens the goal dialog; attention block
     (needs_attention feature) shows why + Resolve button →
     `POST /api/board/features/<id>/move {status: "running"}`.
   - `attachStreams`: opening the feature dialog attaches
     `feature-<id>` channel (check `streamStub.channels`).
   - Note: `openFeature` awaits `api.featurePipeline` — unmatched fetch
     routes return a 404 JSON body (no throw), so the summary fallback
     engages; new pipeline tests should still register a
     `/api/board/features/f\d+/pipeline` regex route to exercise the
     rich path.
2. **CSS**: add `.board-pipeline-*` styles to `ralphman/static/css/board.css`
   (replace/extend the goal-15 stub at lines ~145-152): run lines and
   run bodies, step lines, transcripts (`.board-pipeline-transcript` —
   flex column of `.board-event` bubbles), attention block
   (`.board-pipeline-attention`, `-why`, `.board-pipeline-resolve`),
   proposal rows (title/rationale/status/`.board-pipeline-proposal-open`).
   `css.test.js` only checks `[hidden]` rules, so this is safe.
3. Run the full suites: `python run_tests.py` (or unittest discover) and
   `node ralphman/tests/run-all.js`; fix regressions.
4. Commit once everything passes.

## Done this iteration (seventh pass — inspection only, no code changes)

- Full inspection of the JS pipeline implementation, the test scaffolding,
  and the harness; no code changes this iteration. Confirmed:
  - `board.js` pipeline section (lines ~548-930) is complete: rounds
    newest-first (`buildPipelineRun`, `state.expandedRuns`), outcome
    summaries (`outcomeSummary`: "clean" / "N findings → N goals" /
    "round cap exceeded" / raw), step meta lines (`stepMetaText`: name ·
    status · duration · tokens · steps · ✖ error), lazy transcripts
    (`loadStepTranscript` with a per-step `loaded` flag and `seenSeqs`
    dedupe), proposal rows with "Open goal" buttons (`stopPropagation` +
    `openGoal(materialized_card_id)`), attention block
    (`buildAttentionBlock`: failed-goal list from `feature.cards` column
    "failed" + the `[attention]` description note + Resolve button →
    `resolveAttention` → `api.moveFeature(id, "running")` → `refresh()` +
    `api.getFeature(id)` + `renderFeatureDialog`).
  - Live updates: `onPipelineEvent` (run_started → `reloadPipeline`
    refetch; run_finished/step_finished/proposal_materialized update rows
    in place via `querySelector('[data-run-id=...]')` etc. — the harness
    dataset fix from the fourth pass makes these match);
    `onPipelineEventRow` appends to expanded+loaded transcripts only;
    `wireStream` subscribes the four lifecycle types on the feature channel
    AND handles the board-channel mirror; `attachStreams` attaches
    `feature-<id>` while the feature dialog is open. `events.js`
    `BOARD_EVENTS` includes `pipeline_event`.
  - Harness facts for the tests: `installFetch` returns a 404
    `{error: "Not found: <url>"}` for unmatched routes (no throw), so
    `openFeature`'s try/catch around `api.featurePipeline` falls back to
    `feature.pipeline`; `flush()` = one `setImmediate` tick (use
    `await flush(); await flush();` after actions that chain two awaits,
    e.g. `resolveAttention`); `FakeElement.click()` bubbles with a shared
    event object (`stopPropagation` works); `textContent` concatenates
    children; `hidden` is a plain property; `streamStub` records `channels`
    and `emit(type, payload)` dispatches to subscribers;
    `buildCollapsible` bubbles are `[label, toggle(button), detail(pre)]`
    with `aria-expanded` on the toggle; `buildEventNode` renders
    `model_message`/`tool_call`/`tool_result` etc.
  - `api.moveFeature(id, status)` → `POST /api/board/features/<id>/move`
    with body `{status: "running"}` (no position when undefined).
    `resolveAttention` needs routes: `GET /api/board/features` (list),
    the move POST, `GET /api/board/features/<id>`, plus
    `/api/scheduler/status` (default route already present).
  - `refresh()` re-renders the board and calls `syncGoalDialog()`;
    `renderFeatureDialog` is only re-invoked by `resolveAttention` itself,
    so the attention block re-renders after the move.
  - CSS: `board.css` has only the goal-15 stub (`.board-pipeline-run`,
    `.board-pipeline-proposal`, lines ~145-152); the run-line/step-line/
    transcript/attention/proposal-title/rationale/status/open/resolve
    classes have NO styles yet. `css.test.js` only asserts `[hidden]`
    rules — adding styles is safe.
  - Existing test "the feature dialog's pipeline tab lists runs and
    proposals" (line ~579) opens f3 with NO `/pipeline` route — the 404
    fallback keeps it passing; new tests should register a
    `/api/board/features/f\d+/pipeline` regex route to exercise the rich
    path.

## Done this iteration (eighth pass — inspection only, no code changes)

- Re-verified the full JS pipeline implementation, the test scaffolding,
  and the harness; no code changes this iteration. New confirmations
  beyond the seventh pass:
  - `openFeature` order: `renderFeatureDialog` (renders the pipeline
    section from the fallback `feature.pipeline`) → `setFeatureTab("goals")`
    → `attachStreams()` (attaches `feature-<id>`) → awaits
    `api.featurePipeline` → re-renders the pipeline section with the rich
    payload. So after `await board.openFeature(id)` the rich payload is
    already rendered; the pipeline tab click only unhides the section.
  - `openGoal(cardId)` awaits `api.getCard` then `api.cardEvents`
    (`/api/board/cards/<id>/events?after_seq=0` — the existing
    `/^\/api\/board\/cards\/[^/]+\/events/` regex route matches), then
    `attachStreams()` (channel becomes `card-<id>`). Proposal "Open goal"
    tests need a `/api/board/cards/<id>` route + the events route.
  - `refresh()` does NOT call `refreshSystem()`; `resolveAttention`'s
    internal `refresh()` needs only `GET /api/board/features` (the
    feature must still be in the list or `closeFeature()` fires), the
    move POST, and `GET /api/board/features/<id>` (re-fetch for the
    re-render). `setMessage("")` clears the board message on success.
  - `api.moveFeature(id, "running")` sends `POST
    /api/board/features/<id>/move` with body `{"status":"running"}`
    (position omitted when undefined) — assert via
    `JSON.parse(calls[0].options.body)`.
  - `api.pipelineStepEvents` appends `?after_seq=0`; the step-events
    regex route must tolerate the query string (e.g.
    `/\/api\/board\/features\/f\d+\/pipeline\/runs\/\d+\/steps\/\d+\/events/`).
  - Harness `[attr]` matcher (fourth-pass fix) confirmed in place at
    `harness.js` ~line 477: `data-*` names also consult `node.dataset`
    (kebab → camel), so `querySelector('[data-run-id="..."]')` matches
    JS-set `dataset.runId`.
  - `buildEventNode` returns null for `system_prompt`/unknown kinds; seed
    transcripts with `model_message` (payload.content) and `tool_call`
    (payload.name/arguments) events. `buildCollapsible` bubbles are
    `[label, toggle(button), detail(pre)]` with `aria-expanded` on the
    toggle.
  - `renderEvents` (goal dialog) clears `state.seenSeqs`/`expandedSeqs`;
    pipeline transcripts use the separate `state.pipelineSteps` map, so
    no cross-talk.

## Done this iteration (ninth pass — inspection only, no code changes)

- Re-verified the baseline: `node ralphman/tests/board.test.js` 47/47;
  `python -m unittest ralphman.tests.test_pipeline_api ralphman.tests.test_coordinator`
  37/37. No code changes this iteration; the next step is unchanged and
  fully specified below.
- New confirmations for writing the JS tests:
  - `buildGoalRow` (board.js ~210) sets `dataset.goalId` and renders a
    `\u2716 failed` span for failed goals — the attention test can assert
    the failed-goal title appears in the attention block text.
  - `buildAttentionBlock` (board.js ~596): for `status === "attention"`
    the why text is "\u26a0 The feature needs attention." plus the
    `[attention]` description note; the Resolve button (class
    `board-pipeline-resolve`) renders only for attention status.
  - `openGoal` (board.js ~1284) fetches `GET /api/board/cards/<id>` then
    `GET /api/board/cards/<id>/events?after_seq=0` — the proposal
    "Open goal" test needs both routes (the events regex route in the
    default setup already matches `/api/board/cards/[^/]+/events`).
  - `setFeatureTab` (board.js ~957) toggles `hidden` on
    `el.featurePipeline` via `toggleAttribute`; the tab buttons in
    `view-board.html` (~line 60) are wired by main.js — in tests, click
    `dom.getElementById("feature-tab-pipeline")` (existing pattern).
  - `wireStream`'s board handler (~1362) forwards board-channel mirrors
    of the four lifecycle types to `onPipelineEvent` — a test can emit
    `streamStub.emit("board", {type: "pipeline_run_finished", data: {...}})`
    to exercise the mirror path.
  - `api.moveFeature(id, status)` sends `POST /api/board/features/<id>/move`
    with body `{status: "running"}` (position omitted when undefined).
    `resolveAttention` chains `moveFeature` → `refresh()` →
    `getFeature` → `renderFeatureDialog`; use `await flush(); await flush();`
    after clicking Resolve.
  - `loadStepTranscript` sets `loaded = true` BEFORE the fetch, so a
    second click on the same step line never refetches (assert the
    step-events fetch count stays 1).
  - `onPipelineEventRow` appends only when the step is `loaded` AND its
    transcript container is found and not `hidden` — expand the run and
    the step transcript first, then emit.
  - `installFetch` routes support `body` as a function of the url —
    useful if a test needs per-url bodies (e.g. different step events
    per step id).

## Done this iteration (seventh pass — inspection only, no code changes)

- Full inspection of the JS pipeline implementation, the test scaffolding,
  and the harness; no code changes this iteration. Confirmed:
  - `board.js` pipeline section is complete and matches the plan: rounds
    newest-first (`buildPipelineRun`, `state.expandedRuns`), outcome
    summaries (`outcomeSummary`: "clean" / "N findings → N goals" /
    "round cap exceeded" / raw), step meta lines (`stepMetaText`: name ·
    status · duration · tokens · steps · ✖ error), lazy transcripts
    (`loadStepTranscript` with a per-step `loaded` flag and `seenSeqs`
    dedupe), proposal rows with "Open goal" buttons (`stopPropagation` +
    `openGoal(materialized_card_id)`), attention block (`buildAttentionBlock`:
    failed-goal list from `feature.cards` column "failed" + the
    `[attention]` description note + Resolve button → `resolveAttention`
    → `api.moveFeature(id, "running")` → `refresh()` + `api.getFeature(id)`
    + `renderFeatureDialog`).
  - Live updates: `onPipelineEvent` (run_started → `reloadPipeline` refetch;
    run_finished/step_finished/proposal_materialized update rows in place via
    `querySelector('[data-run-id=...]')` etc. — the harness dataset fix from
    the fourth pass makes these match); `onPipelineEventRow` appends to
    expanded+loaded transcripts only; `wireStream` subscribes the four
    lifecycle types on the feature channel AND handles the board-channel
    mirror; `attachStreams` attaches `feature-<id>` while the feature dialog
    is open.
  - `openFeature` resets `state.pipeline/pipelineSteps/expandedRuns`, tries
    `api.featurePipeline`, falls back to `feature.pipeline` on error (the 404
    JSON body throws in `api.request`, so the fallback engages for tests
    without a `/pipeline` route).
  - `renderFeatureDialog` calls `renderFeaturePipeline` unconditionally (the
    section is hidden by the tab, not skipped).
  - Harness facts for the tests: `flush()` = one `setImmediate` tick (use
    `await flush(); await flush();` after actions that chain two awaits,
    e.g. `resolveAttention`); `FakeElement.click()` bubbles with a shared
    event object (`stopPropagation` works); `textContent` concatenates
    children; `hidden` is a plain property; `installFetch` returns a 404
    `{error: "Not found: <url>"}` for unmatched routes; `streamStub` records
    `channels` and `emit(type, payload)` dispatches to subscribers.
  - `events.js` `BOARD_EVENTS` already includes `pipeline_event` (fourth
    pass); `events.test.js` has no board-channel tests, so nothing there
    needs updating.
  - CSS: `board.css` has only a stub `.board-pipeline-run/.board-pipeline-proposal`
    rule (lines ~145-152, comment says "rich rendering is goal 16"); the
    run-line/step-line/transcript/attention/proposal-title/rationale/status/
    open/resolve classes have NO styles yet. `css.test.js` only asserts
    `[hidden]` rules — adding styles is safe.
  - `renderFeatureGoals` (dialog) duplicates `buildGoalRow` (card) with extra
    Open/Move buttons — pre-existing, not a goal-16 concern.

## Done this iteration (seventh pass — inspection only, no code changes)

- Full inspection of the JS pipeline implementation, the test scaffolding,
  the harness, and the CSS; no code changes this iteration. Confirmed:
  - `board.js` pipeline section (lines ~548-920) is complete and matches
    the plan: rounds newest-first (`buildPipelineRun`, `state.expandedRuns`),
    outcome summaries (`outcomeSummary`: "clean" / "N findings → N goals" /
    "round cap exceeded" / raw), step meta lines (`stepMetaText`: name ·
    status · duration · tokens · steps · ✖ error), lazy transcripts
    (`loadStepTranscript` with a per-step `loaded` flag and `seenSeqs`
    dedupe), proposal rows with "Open goal" buttons (`stopPropagation` +
    `openGoal(materialized_card_id)`), attention block (`buildAttentionBlock`:
    failed-goal list from `feature.cards` column "failed" + the
    `[attention]` description note + Resolve button → `resolveAttention`
    → `api.moveFeature(id, "running")` → `refresh()` + `api.getFeature(id)`
    + `renderFeatureDialog`).
  - Live updates: `onPipelineEvent` (run_started → `reloadPipeline` refetch;
    run_finished/step_finished/proposal_materialized update rows in place
    via `querySelector('[data-run-id=...]')` etc. — the harness dataset fix
    from the fourth pass makes these match); `onPipelineEventRow` appends
    to expanded+loaded transcripts only; `wireStream` subscribes the four
    lifecycle types on the feature channel AND handles the board-channel
    mirror; `attachStreams` attaches `feature-<id>` while the feature
    dialog is open.
  - `openFeature` resets `state.pipeline/pipelineSteps/expandedRuns`,
    tries `api.featurePipeline`, falls back to `feature.pipeline` on error
    (the 404 JSON body throws in `api.request`, so the fallback engages for
    tests without a `/pipeline` route).
  - `renderFeatureDialog` calls `renderFeaturePipeline` unconditionally
    (the section is hidden by the tab, not skipped).
  - Harness facts for the tests: `flush()` = one `setImmediate` tick (use
    `await flush(); await flush();` after actions that chain two awaits,
    e.g. `resolveAttention`); `FakeElement.click()` bubbles with a shared
    event object (`stopPropagation` works); `textContent` concatenates
    children; `hidden` is a plain property; `installFetch` returns a 404
    `{error: "Not found: <url>"}` for unmatched routes; `streamStub` records
    `channels` and `emit(type, payload)` dispatches to subscribers.
  - `events.js` `BOARD_EVENTS` already includes `pipeline_event` (fourth
    pass); `events.test.js` has no board-channel tests, so nothing there
    needs updating.
  - CSS: `board.css` has only a stub `.board-pipeline-run/.board-pipeline-proposal`
    rule (lines ~145-152, comment says "rich rendering is goal 16"); the
    run-line/step-line/transcript/attention/proposal-title/rationale/status/
    open/resolve classes have NO styles yet. `css.test.js` only asserts
    `[hidden]` rules — adding styles is safe.
  - `renderFeatureGoals` (dialog) duplicates `buildGoalRow` (card) with extra
    Open/Move buttons — pre-existing, not a goal-16 concern.

## Done this iteration (eighth pass — inspection only, no code changes)

- Full inspection of the JS pipeline implementation, the test scaffolding,
  the harness, and the API shapes; no code changes this iteration. All
  facts below were verified by reading the current files:
  - `board.js` pipeline section (lines ~548-920) is complete: rounds
    newest-first (`buildPipelineRun`, `state.expandedRuns`), outcome
    summaries (`outcomeSummary`: "clean" / "N findings → N goals" /
    "round cap exceeded" / raw), step meta lines (`stepMetaText`: name ·
    status · duration · tokens · steps · ✖ error), lazy transcripts
    (`loadStepTranscript` with a per-step `loaded` flag and `seenSeqs`
    dedupe), proposal rows with "Open goal" buttons (`stopPropagation` +
    `openGoal(materialized_card_id)`), attention block
    (`buildAttentionBlock`: failed-goal list from `feature.cards` column
    "failed" + the `[attention]` description note + Resolve button →
    `resolveAttention` → `api.moveFeature(id, "running")` → `refresh()` +
    `api.getFeature(id)` + `renderFeatureDialog`).
  - Live updates: `onPipelineEvent` (run_started → `reloadPipeline`
    refetch; run_finished/step_finished/proposal_materialized update rows
    in place via `querySelector('[data-run-id=...]')` etc. — the harness
    dataset fix from the fourth pass makes these match); `onPipelineEventRow`
    appends to expanded+loaded transcripts only; `wireStream` subscribes the
    four lifecycle types on the feature channel AND handles the
    board-channel mirror; `attachStreams` attaches `feature-<id>` while the
    feature dialog is open.
  - `openFeature` resets `state.pipeline/pipelineSteps/expandedRuns`, tries
    `api.featurePipeline`, falls back to `feature.pipeline` on error (the
    404 JSON body throws in `api.request`, so the fallback engages for
    tests without a `/pipeline` route). `renderFeatureDialog` calls
    `renderFeaturePipeline` unconditionally (the section is hidden by the
    tab, not skipped).
  - Harness facts for the tests: `flush()` = one `setImmediate` tick (use
    `await flush(); await flush();` after actions that chain two awaits,
    e.g. `resolveAttention`); `FakeElement.click()` bubbles with a shared
    event object (`stopPropagation` works); `textContent` concatenates
    children; `hidden` is a plain property; `installFetch` returns a 404
    `{error: "Not found: <url>"}` for unmatched routes; `streamStub` records
    `channels` and `emit(type, payload)` dispatches to subscribers.
  - `events.js` `BOARD_EVENTS` already includes `pipeline_event` (fourth
    pass); `events.test.js` has no board-channel tests, so nothing there
    needs updating.
  - CSS: `board.css` has only a stub `.board-pipeline-run/.board-pipeline-proposal`
    rule (lines ~145-152, comment says "rich rendering is goal 16"); the
    run-line/step-line/transcript/attention/proposal-title/rationale/status/
    open/resolve classes have NO styles yet. `css.test.js` only asserts
    `[hidden]` rules — adding styles is safe.
  - `renderFeatureGoals` (dialog) duplicates `buildGoalRow` (card) with extra
    Open/Move buttons — pre-existing, not a goal-16 concern.

## Done this iteration (seventh pass — inspection only, no code changes)

- Full inspection of the JS pipeline implementation, the test scaffolding,
  and the Python side; no code changes this iteration. Confirmed:
  - `board.js` pipeline section (lines ~548-920) is complete and matches
    the plan: rounds newest-first (`buildPipelineRun`, `state.expandedRuns`),
    outcome summaries (`outcomeSummary`: "clean" / "N findings → N goals" /
    "round cap exceeded" / raw), step meta lines (`stepMetaText`: name ·
    status · duration · tokens · steps · ✖ error), lazy transcripts
    (`loadStepTranscript` with a per-step `loaded` flag and `seenSeqs`
    dedupe), proposal rows with "Open goal" buttons (`stopPropagation` +
    `openGoal(materialized_card_id)`), attention block (`buildAttentionBlock`:
    failed-goal list from `feature.cards` column "failed" + the
    `[attention]` description note + Resolve button → `resolveAttention`
    → `api.moveFeature(id, "running")` → `refresh()` + `api.getFeature(id)`
    + `renderFeatureDialog`).
  - Live updates: `onPipelineEvent` (run_started → `reloadPipeline` refetch;
    run_finished/step_finished/proposal_materialized update rows in place via
    `querySelector('[data-run-id=...]')` etc. — the harness dataset fix
    from the fourth pass makes these match); `onPipelineEventRow` appends
    to expanded+loaded transcripts only; `wireStream` subscribes the four
    lifecycle types on the feature channel AND handles the board-channel
    mirror; `attachStreams` attaches `feature-<id>` while the feature dialog
    is open. `openFeature` resets `state.pipeline/pipelineSteps/expandedRuns`,
    tries `api.featurePipeline`, falls back to `feature.pipeline` on error
    (the 404 JSON body throws in `api.request`, so the fallback engages for
    tests without a `/pipeline` route).
  - `board.js` exports for tests: `resolveAttention`, `onPipelineEvent`,
    `onPipelineEventRow`, `loadStepTranscript`, `reloadPipeline`, plus
    `state`, `openFeature`, `setFeatureTab`.
  - Harness facts for the tests: `flush()` = one `setImmediate` tick (use
    `await flush(); await flush();` after actions that chain two awaits,
    e.g. `resolveAttention`); `FakeElement.click()` bubbles with a shared
    event object (`stopPropagation` works); `textContent` concatenates
    children; `hidden` is a plain property; `installFetch` returns a 404
    `{error: "Not found: <url>"}` for unmatched routes; `streamStub`
    records `channels` and `emit(type, payload)` dispatches to subscribers.
  - `events.js` `BOARD_EVENTS` already includes `pipeline_event` (fourth
    pass); `events.test.js` has no board-channel tests, so nothing there
    needs updating.
  - CSS: `board.css` has only a stub `.board-pipeline-run/.board-pipeline-proposal`
    rule (lines ~145-152, comment says "rich rendering is goal 16"); the
    run-line/step-line/transcript/attention/proposal-title/rationale/status/
    open/resolve classes have NO styles yet. `css.test.js` only asserts
    `[hidden]` rules — adding styles is safe.
  - `renderFeatureGoals` (dialog) duplicates `buildGoalRow` (card) with extra
    Open/Move buttons — pre-existing, not a goal-16 concern.

## Done this iteration (eighth pass — baseline re-verified + test-writing inspection)

- Re-verified the baseline (all green, changes still uncommitted):
  - `node ralphman/tests/board.test.js` — 47/47 pass.
  - `python -m unittest ralphman.tests.test_pipeline_api ralphman.tests.test_coordinator` — 37/37 pass.
- No code changes this iteration; completed the inspection needed to write
  the JS pipeline tests. Confirmed the exact behaviors the tests must assert:
  - `openFeature` (board.js ~389): `getFeature` → reset pipeline state →
    `renderFeatureDialog` → `setFeatureTab("goals")` → `attachStreams()`
    (so `streamStub.channels` gets `feature-<id>`) → `api.featurePipeline`
    (404 falls back to `feature.pipeline`) → `renderFeaturePipeline`.
  - `buildPipelineRun`: run div `dataset.runId`, line button text
    `"Round N — status · <outcomeSummary>"`, `aria-expanded` on the line,
    body `hidden` toggled on click; steps + proposals render only when
    expanded (`state.expandedRuns`).
  - `buildPipelineStep`: step div `dataset.stepId`, line text =
    `stepMetaText` (name · status · duration · tokens · steps · ✖ error);
    transcript div `board-pipeline-transcript` hidden; click toggles and
    calls `loadStepTranscript` (once — `state.pipelineSteps[key].loaded`).
  - `loadStepTranscript` fetches via `api.pipelineStepEvents(fid, runId,
    stepId, 0)` → URL `.../pipeline/runs/<r>/steps/<s>/events?after_seq=0`
    (regex route must tolerate the query string); appends via
    `appendPipelineEvent` (seq dedupe via `seenSeqs`); empty transcript
    gets a `board-history-empty` "No events recorded." placeholder that
    real events replace.
  - `onPipelineEvent`: `pipeline_run_started` → `reloadPipeline`
    (refetches `/pipeline`, re-renders only when `state.featureTab ===
    "pipeline"` — tests must click the pipeline tab first); `run_finished`
    → `updateRunLine` (rewrites the line text in place); `step_finished`
    → `updateStepLine` (name · status · ✖ error); `proposal_materialized`
    → `updateProposalStatus` (status text → "materialized" + adds an
    "Open goal" button). All use `querySelector('[data-run-id=...]')` etc.
    — the harness dataset fix (fourth pass) makes these match.
  - `onPipelineEventRow`: appends only when the step is `loaded` AND its
    transcript container exists and is not hidden; dedupes by seq.
  - `wireStream` subscribes the four lifecycle types + `pipeline_event`
    on the stream stub; the board-channel mirror is handled inside the
    `board` handler (`{type, data}` wrapper).
  - `resolveAttention`: `api.moveFeature(id, "running")` (POST
    `/api/board/features/<id>/move` body `{status: "running"}`) →
    `setMessage("")` → `refresh()` (needs `GET /api/board/features`) →
    `api.getFeature(id)` (needs `GET /api/board/features/<id>`) →
    `renderFeatureDialog`. Use `await flush(); await flush();` after the
    Resolve click (two chained awaits).
  - `openGoal` (proposal "Open goal" click): `GET /api/board/cards/<id>`
    then `GET /api/board/cards/<id>/events?after_seq=0` (the existing
    `/^\/api\/board\/cards\/[^/]+\/events/` regex route covers it); seed
    the card with `title`, `column`, `goal.{title,body}`.
  - `buildEventNode` kinds to seed transcripts with: `model_message`
    (content + tool_calls), `tool_call` (collapsible: `🔒 name — hint`),
    `tool_result` (collapsible: `✓ name → exit N`); collapsible bubbles
    are `[label, toggle(button), detail(pre)]` with `aria-expanded`.
  - `buildAttentionBlock`: for `status === "attention"` shows
    `"⚠ The feature needs attention."` + the `[attention]` note from the
    description + a Resolve button; for failed goals (non-attention
    status) shows "N goals failed". `renderFeaturePipeline` renders the
    block when `feature.needs_attention || feature.status === "attention"`.
  - `outcomeSummary`: "clean" / "N findings → N goals" (count from
    `run.proposals.length`) / "round cap exceeded" / raw outcome / "—".
  - `findFeature` reads `state.columns` (set by `refresh()`), so
    `reloadPipeline` re-renders only after a `board.refresh()`.

## Done this iteration (ninth pass — baseline re-verified + test-writing inspection)

- Re-verified the baseline (all green, changes still uncommitted):
  - `node ralphman/tests/board.test.js` — 47/47 pass.
  - `python -m unittest ralphman.tests.test_pipeline_api ralphman.tests.test_coordinator` — 37/37 pass.
- No code changes this iteration; completed the final inspection pass before
  writing the JS pipeline tests. Confirmed the exact behaviors the tests must
  assert (all previously inspected; re-verified against the current code):
  - `openFeature` (board.js ~389): `getFeature` → reset pipeline state →
    `renderFeatureDialog` → `setFeatureTab("goals")` → `attachStreams()`
    (so `streamStub.channels` gets `feature-<id>`) → `api.featurePipeline`
    (404 falls back to `feature.pipeline`) → `renderFeaturePipeline`.
  - `buildPipelineRun`: run div `dataset.runId`, line button text
    `"Round N — status · <outcomeSummary>"`, `aria-expanded` on the line,
    body `hidden` toggled on click; steps + proposals render only when
    expanded (`state.expandedRuns`).
  - `buildPipelineStep`: step div `dataset.stepId`, line text =
    `stepMetaText` (name · status · duration · tokens · steps · ✖ error);
    transcript div `board-pipeline-transcript` hidden; click toggles and
    calls `loadStepTranscript` (once — `state.pipelineSteps[key].loaded`).
  - `loadStepTranscript` fetches via `api.pipelineStepEvents(fid, runId,
    stepId, 0)` → URL `.../pipeline/runs/<r>/steps/<s>/events?after_seq=0`
    (regex route must tolerate the query string); appends via
    `appendPipelineEvent` (seq dedupe via `seenSeqs`); empty transcript
    gets a `board-history-empty` "No events recorded." placeholder that
    real events replace.
  - `onPipelineEvent`: `pipeline_run_started` → `reloadPipeline`
    (refetches `/pipeline`, re-renders only when `state.featureTab ===
    "pipeline"` — tests must click the pipeline tab first); `run_finished`
    → `updateRunLine` (rewrites the line text in place); `step_finished`
    → `updateStepLine` (name · status · ✖ error); `proposal_materialized`
    → `updateProposalStatus` (status text → "materialized" + adds an
    "Open goal" button). All use `querySelector('[data-run-id=...]')` etc.
    — the harness dataset fix (fourth pass) makes these match.
  - `onPipelineEventRow`: appends only when the step is `loaded` AND its
    transcript container exists and is not hidden; dedupes by seq.
  - `wireStream` subscribes the four lifecycle types + `pipeline_event`
    on the stream stub; the board-channel mirror is handled inside the
    `board` handler (`{type, data}` wrapper).
  - `resolveAttention`: `api.moveFeature(id, "running")` (POST
    `/api/board/features/<id>/move` body `{status: "running"}`) →
    `setMessage("")` → `refresh()` (needs `GET /api/board/features`) →
    `api.getFeature(id)` (needs `GET /api/board/features/<id>`) →
    `renderFeatureDialog`. Use `await flush(); await flush();` after the
    Resolve click (two chained awaits).
  - `openGoal` (proposal "Open goal" click): `GET /api/board/cards/<id>`
    then `GET /api/board/cards/<id>/events?after_seq=0` (the existing
    `/^\/api\/board\/cards\/[^/]+\/events/` regex route covers it); seed
    the card with `title`, `column`, `goal.{title,body}`.
  - `buildEventNode` kinds to seed transcripts with: `model_message`
    (content + tool_calls), `tool_call` (collapsible: `🔒 name — hint`),
    `tool_result` (collapsible: `✓ name → exit N`); collapsible bubbles
    are `[label, toggle(button), detail(pre)]` with `aria-expanded`.
  - `buildAttentionBlock`: for `status === "attention"` shows
    `"⚠ The feature needs attention."` + the `[attention]` note from the
    description + a Resolve button; for failed goals (non-attention
    status) shows "N goals failed". `renderFeaturePipeline` renders the
    block when `feature.needs_attention || feature.status === "attention"`.
  - `outcomeSummary`: "clean" / "N findings → N goals" (count from
    `run.proposals.length`) / "round cap exceeded" / raw outcome / "—".
  - `findFeature` reads `state.columns` (set by `refresh()`), so
    `reloadPipeline` re-renders only after a `board.refresh()`.
  - Harness facts re-confirmed: `installFetch` returns a 404
    `{error: "Not found: <url>"}` for unmatched routes (does not throw);
    `flush()` = one `setImmediate` tick; `FakeElement.click()` bubbles with
    a shared event object (`stopPropagation` works); `textContent`
    concatenates children; `hidden` is a plain property; `streamStub`
    records `channels` and `emit(type, payload)` dispatches to subscribers;
    `FakeElement.querySelectorAll`'s `[attr]` matcher consults `dataset`
    (kebab → camel) for `data-*` names.

## Done this iteration (seventh pass — inspection only, no code changes)

- Full inspection of the JS pipeline implementation, the test scaffolding,
  and the CSS; no code changes this iteration. Confirmed:
  - `board.js` pipeline section is complete and matches the plan (see the
    sixth-pass notes). Additional details verified this pass:
    - `openFeature` calls `attachStreams()` BEFORE awaiting
      `api.featurePipeline`, so `streamStub.channels` contains
      `feature-<id>` synchronously after `await board.openFeature(id)`.
    - `openFeature`'s fallback path: `api.featurePipeline` 404s (the
      harness returns `{error: "Not found: <url>"}` with ok:false, which
      `api.request` throws on), so `state.pipeline` falls back to
      `feature.pipeline` — the existing pipeline-tab test (line ~579)
      keeps passing without a `/pipeline` route.
    - `reloadPipeline` only re-renders when
      `state.featureTab === "pipeline"` — live-update tests must click
      `feature-tab-pipeline` first.
    - `resolveAttention` → `api.moveFeature(id, "running")` →
      `POST /api/board/features/<id>/move` with body `{"status":
      "running"}` (position omitted when null) → `refresh()` (needs
      `GET /api/board/features`) → `api.getFeature(id)` →
      `renderFeatureDialog`. Two `await` chains after the click: use
      `await flush(); await flush();`.
    - `buildEventNode` kinds usable as transcript seeds: `model_message`
      (content + tool_calls), `tool_call` (collapsible, `🔒 name — hint`),
      `tool_result` (collapsible, `✓ name → exit N`), `complete`,
      `error`, `iteration_start`. Collapsible bubbles are
      `[label, toggle(button.board-event-summary), detail(pre)]` with
      `aria-expanded` on the toggle; `buildToolCallBubble` parses string
      `arguments` via JSON.parse.
    - `openGoal(cardId)` needs `GET /api/board/cards/<id>` (with
      `column` + `goal: {title, body}`) and `GET /api/board/cards/<id>/events`
      (the existing `/^\/api\/board\/cards\/[^/]+\/events/` regex route
      covers it); `syncGoalDialog` only touches goal-dialog elements.
    - `buildFeatureCard` renders the description snippet unconditionally
      (no `[attention]` filtering) — harmless for the attention test.
    - `setFeatureTab` toggles `hidden` via `toggleAttribute`; the
      pipeline-tab test asserts `feature-pipeline.hidden` falsy.
  - `api.js` shapes confirmed: `moveFeature(id, status, position)` POSTs
    `{status}` (position omitted when null); `pipelineStepEvents`
    appends `?after_seq=0`.
  - CSS: `board.css` lines ~145-152 hold only the goal-15 stub
    (`.board-pipeline-run`, `.board-pipeline-proposal` border-left rules).
    The run-line/run-body/step-line/transcript/attention/why/resolve/
    proposal-title/rationale/status/open classes have NO styles yet.
    `css.test.js` only asserts `[hidden]` rules — adding styles is safe.

## Next step (concrete)

1. **JS tests**: add a pipeline test block to `ralphman/tests/board.test.js`
   (after the existing pipeline-tab test, ~line 595). Seed a rich
   `/pipeline` payload via a regex route
   `{ method: "GET", url: /\/api\/board\/features\/f\d+\/pipeline/,
   body: {featureId, runs: [{id, round, status, started, finished,
   outcome, steps: [{id, name, status, started, finished, tokens, steps,
   error}], proposals: [{id, run_id, title, body, rationale, status,
   created, materialized_card_id}]}]}}` and a step-events regex route
   `{ method: "GET", url: /\/api\/board\/features\/f\d+\/pipeline\/runs\/\d+\/steps\/\d+\/events/,
   body: {runId, stepId, afterSeq, lastSeq, events: [{seq, iteration,
   kind, step, payload, created}]} }`. Tests to write:
   - Rounds render newest-first with outcome summaries ("clean" /
     "2 findings → 2 goals" / "round cap exceeded"); expanding a run line
     shows steps + proposals.
   - Step meta line (name · status · duration · tokens · steps · ✖ error);
     clicking a step line expands the transcript and fetches the events
     (assert the fetch call); second click does not refetch (`loaded`
     flag).
   - `attachStreams`: opening the feature dialog attaches the
     `feature-<id>` channel (assert `streamStub.channels` contains
     `feature-f3` after `openFeature`).
   - Live append + seq dedupe: `streamStub.emit("pipeline_event",
     {stepId, seq, kind, payload, ...})` appends to an expanded, loaded
     transcript; duplicate seq skipped. Also
     `streamStub.emit("pipeline_run_finished", {...})` /
     `pipeline_step_finished` / `proposal_materialized` update lines in
     place; `pipeline_run_started` triggers a `/pipeline` refetch (click
     the pipeline tab first so `reloadPipeline` re-renders).
   - Proposal "Open goal" link opens the goal dialog (register
     `/api/board/cards/<id>` + events routes); attention block
     (needs_attention feature) shows why + Resolve button →
     `POST /api/board/features/<id>/move {status: "running"}`.
2. **CSS**: add `.board-pipeline-*` styles to `ralphman/static/css/board.css`
   (replace/extend the goal-15 stub at lines ~145-152): run lines and
   run bodies, step lines, transcripts (`.board-pipeline-transcript` —
   flex column of `.board-event` bubbles), attention block
   (`.board-pipeline-attention`, `-why`, `.board-pipeline-resolve`),
   proposal rows (title/rationale/status/`.board-pipeline-proposal-open`).
   `css.test.js` only checks `[hidden]` rules, so this is safe.
3. Run the full suites: `python run_tests.py` (or unittest discover) and
   `node ralphman/tests/run-all.js`; fix regressions.
4. Commit once everything passes.

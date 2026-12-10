# Progress — Goal 14: Feature coordinator

## Iteration 1 (planning + inspection)

Inspected the workspace. Key facts gathered:

- `ralphman/scheduler.py`: single-worker scheduler; `_apply_result` is the
  rollup hook point; `_next_todo_card` is the eligibility/ordering point.
- `ralphman/scheduler_service.py`: wiring pattern (lazy `paths.scheduler`,
  start/stop/status helpers, SSE publish via `board_api._publish_board`).
- `ralphman/agent/runner.py` (`run_agent`) + `ralphman/agent/sinks.py`
  (`PipelineEventSink`) exist (goal 13); `tools/review_registry.py` is pure
  (no `propose_goal` — that lands here).
- Board schema (migration 11) has `pipeline_runs`, `pipeline_steps`,
  `pipeline_events`, `goal_proposals`; `features` has `needs_attention`;
  `BoardStore` has feature CRUD, `cards_for_feature`, `feature_rollup`,
  `feature_history`, `update_feature(needs_attention=...)`.
- Settings: `reviewPipeline` (list of steps: name/systemPrompt/model/
  maxIterations/maxSteps), `maxPipelineRounds` (default 5),
  `resolve_review_pipeline(settings, feature=None)`.
- Test style: `ralphman/tests/test_scheduler.py` (fake runner, temp-dir
  BoardStore, `wait_for` helper); `test_board_api.py` (real HTTP server on
  ephemeral port, `paths.configure` to temp dir).
- `run_tests.py` suites: tests, feeder, tools, ralphman, loop, js.

## Design decisions (settled in this iteration)

1. **Coordinator module**: `ralphman/coordinator.py` — `Coordinator` class
   with `start/stop/is_running/recover`, `on_card_done/on_card_failed`
   hooks (called by the scheduler from `_apply_result`), `run_pipeline`
   (inline on the coordinator thread), `materialize_proposals`,
   `refresh_attention`.
2. **Single-worker coordination**: the scheduler calls the coordinator
   inline from `_apply_result` (scheduler thread == coordinator thread;
   the pipeline runs while no goal loop is in flight). The coordinator's
   own thread only does periodic attention-flag refresh + recovery of
   stale `reviewing` features. Documented in the module docstring.
3. **Scheduler eligibility**: new `Scheduler.eligibility` hook
   (`(card) -> bool`, default None = today's behaviour). The coordinator
   installs a hook implementing: queue-wide blocks (any feature
   `attention` or `reviewing` → no feature-scoped card eligible), FIFO by
   feature position, plain cards (no feature_id) always eligible.
4. **`propose_goal`**: new `tools/propose_goal.py` (spec + pure function
   taking a BoardStore); new `tools/consolidation_registry.py` = review
   registry + `propose_goal`. `ralphman/agent/runner.py` gains an
   optional `registry` parameter (default review registry) so the
   consolidation run binds the consolidation registry. The coordinator
   binds the current feature/run via a `proposal_context` callable.
5. **Wiring**: `paths.coordinator` slot; `scheduler_service` gains
   `get_coordinator`, `coordinator_start/stop/status`, `system_start/stop`,
   `system_status`; `/api/scheduler/status` gains a `coordinator` key;
   new endpoints `POST /api/coordinator/start`, `DELETE /api/coordinator/stop`,
   `POST /api/system/start`, `POST /api/system/stop`.
6. **Crash recovery**: `Coordinator.recover()` marks in-flight runs of
   `reviewing` features `failed` and flags the feature `attention` with a
   note; no auto re-run.

## Iteration 1 (done so far)

Completed:

- **`tools/propose_goal.py`** (new): `TOOL_SPEC` + pure `propose_goal(store,
  arguments, feature_id=, run_id=)` function; validates the coordinator-bound
  feature/run context and non-empty title; calls `store.record_proposal(...)`.
  NOTE: `BoardStore.record_proposal` does NOT exist yet — must be added to
  `ralphman/board.py` (insert a `goal_proposals` row, status `proposed`,
  return the new proposal id).
- **`tools/consolidation_registry.py`** (new): review registry TOOLS +
  `propose_goal` spec; builds `execute_tool`/`tool_metadata` from `tools.core`.
  Verified import: TOOLS = [run_command, read_file, write_file, edit_file,
  propose_goal].
- **`tools/core.py`**: added `PROPOSE_GOAL_TOOL` frozenset, imports of
  `PROPOSE_GOAL_SPEC`/`propose_goal`, a `propose_goal` dispatch branch in
  `make_execute_tool` (uses new `proposal_context` kwarg; resolves the board
  store; degrades to error strings), and a `propose_goal` label branch in
  `make_tool_metadata`.
- **`ralphman/agent/runner.py`**: `run_agent` now accepts `registry` (default
  `tools.review_registry`; consolidation passes `tools.consolidation_registry`)
  and `proposal_context`; `_AgentState` carries `execute_tool`/`tool_metadata`/
  `tool_specs`/`proposal_context`; `_default_chat` accepts `tool_specs`;
  `_run_iteration` passes `tool_specs` to chat only when the client accepts it
  (`_chat_accepts_tool_specs` via inspect.signature, so existing FakeChat
  tests keep working); tool execution forwards `proposal_context`.
  NOT yet verified by running the agent-runner test suite.

## Iteration 2 (done so far)

Completed and verified:

- **`ralphman/board.py`**: new pipeline/proposal store helpers —
  `create_pipeline_run`, `get_pipeline_run`, `finish_pipeline_run`,
  `list_pipeline_runs`, `create_pipeline_step`, `finish_pipeline_step`,
  `list_pipeline_steps`, `record_proposal`, `list_proposals`,
  `mark_proposal_materialized` (all write into migration-11 tables;
  `record_proposal` validates feature/run existence and non-empty title).
- **`tools/core.py`**: `propose_goal` dispatch branch in
  `make_execute_tool` (new `proposal_context` kwarg; resolves the board
  store via `tools.board_support`; degrades to error strings) and a
  `propose_goal` label branch in `make_tool_metadata`. Verified:
  consolidation registry TOOLS = [run_command, read_file, write_file,
  edit_file, propose_goal]; unbound call returns the error string.
- **`ralphman/agent/runner.py`**: `run_agent` accepts `registry` (default
  `tools.review_registry`) and `proposal_context`; `_AgentState` carries
  `execute_tool`/`tool_metadata`/`tool_specs`/`proposal_context`; the
  default chat client accepts `tool_specs` (injected only when the chat
  callable's signature has it, so FakeChat tests keep working). Verified:
  `ralphman.agent.tests.test_runner` + `test_sinks` pass (21 tests OK).
- **`ralphman/scheduler.py`**: coordinator hooks — `eligibility`
  (`(card) -> bool`, raising hook = not eligible), `order_key`
  (`(card) -> tuple` replacing the `(position, id)` pick key), and
  `on_card_done`/`on_card_failed` called inline from `_apply_result`
  (after the lifecycle move; exceptions swallowed). Verified:
  `ralphman.tests.test_scheduler` passes (19 tests OK).
- **`ralphman/coordinator.py`** (new, ~600 lines): `Coordinator` class —
  `start/stop/is_running/recover`, `on_card_done` (rollup: all cards
  done + feature `running` → `reviewing` + `run_pipeline` inline),
  `on_card_failed` (needs_attention flag), `refresh_attention` (flag
  clears automatically when no failed cards remain; `attention`-status
  features keep the flag until the user moves them), `card_eligible`
  (queue-wide block on any `attention`/`reviewing` feature; plain cards
  always eligible), `feature_order_key` (FIFO by feature position),
  `set_feature_status`/`start_feature`, `run_pipeline` (round = existing
  runs + 1; cap check → `attention` + note; review steps in order via
  `PipelineEventSink` + injected agent runner; consolidation with the
  consolidation registry + `(feature_id, run_id)` proposal context;
  materialization → `running`, zero proposals → `complete`),
  `_materialize` (todo cards, `feature_id` set, goal text from
  title/body/rationale; proposals marked `materialized` with card id),
  `recover()` (stale `reviewing` features: in-flight runs → `failed`,
  feature flagged `attention` with a note; no auto re-run). Housekeeping
  daemon thread does only the periodic attention refresh. Smoke-tested
  manually: rollup → clean round → feature `complete`, run row recorded.
- **`ralphman/paths.py`**: `coordinator` slot; `configure()` stops and
  resets it alongside the scheduler.
- **`ralphman/scheduler_service.py`**: `get_coordinator` (lazy build,
  wires hooks), `_wire_coordinator_hooks` (idempotent; eligibility +
  order_key + done/failed hooks), `coordinator_status_payload`,
  `scheduler_status` gains a `coordinator` key, `coordinator_start/stop`,
  `system_start/stop`, `system_status`.

NOT yet done (next iteration):

- `server.py` routes: `POST /api/coordinator/start`,
  `DELETE /api/coordinator/stop`, `POST /api/system/start`,
  `POST /api/system/stop`; `main()` should call
  `get_coordinator().recover()` at startup (alongside the scheduler's);
  `processes.shutdown_all` must stop `paths.coordinator`.
- Tests: `ralphman/tests/test_coordinator.py` (fake agent runner per the
  injected `agent_runner` callable; rollup/clean/findings/cap/failure/
  eligibility/recovery/materialization cases), endpoint tests in
  `test_board_api.py` style (coordinator + system start/stop, status
  keys), update `test_module_split.py` (add `coordinator` to the paths
  names; add the new scheduler_service names: `get_coordinator`,
  `coordinator_start/stop`, `system_start/stop`, `system_status`,
  `coordinator_status_payload`).
- Full suite: `python run_tests.py --python-only`; then commit.

Note: the coordinator's `run_pipeline` returns None when the coordinator
is not running (is_running gate) — endpoint tests must start the
coordinator before expecting pipelines. The `order_key` hook was added
to the scheduler this iteration (design decision 3 extended): FIFO by
feature position is implemented via the hook, not inside the scheduler.

## Iteration 3 (done so far)

Completed and verified:

- **`ralphman/server.py`**: new routes — `POST /api/coordinator/start`,
  `POST /api/system/start` (in `do_POST`), `DELETE /api/coordinator/stop`,
  `POST /api/system/stop` (in `do_DELETE`), each delegating to
  `scheduler_service` and returning `{"ok", "message"}` with 200/409.
  `main()` now calls `scheduler_service.get_coordinator().recover()` at
  startup (right after the scheduler's recovery).
- **`ralphman/processes.py`**: `shutdown_all` stops `paths.coordinator`
  (after the scheduler) so an in-flight pipeline is cancelled on exit.
- **`ralphman/board.py` bug fix**: `update_feature` recorded the feature
  status history AFTER the UPDATE, so `from_column` was the NEW status
  (history rows read `reviewing → reviewing`). Now the pre-update status
  is read before the UPDATE. Verified: `test_board` + `test_features_api`
  pass (173 tests OK).
- Verified `import server, processes, scheduler_service` succeeds with the
  new routes.

Inspected (for the test-writing step, all confirmed present):

- `Coordinator` API: `start/stop/is_running/recover`, `on_card_done`,
  `on_card_failed`, `refresh_attention`, `card_eligible`,
  `feature_order_key`, `run_pipeline` (returns None unless
  `is_running`), `_materialize`, `GOAL_TEXT_TEMPLATE`,
  `RECOVERY_ERROR`. `agent_runner` is injected as a keyword callable
  `(goal_text, instructions, sink, settings, cancel_event, *, model,
  max_iterations, max_steps, registry, proposal_context, workspace)`;
  `settings_provider` is a zero-arg callable returning the settings dict
  (`reviewPipeline` steps need non-empty `name` + `systemPrompt`).
- Store helpers confirmed: `create_pipeline_run(feature_id, round)`,
  `finish_pipeline_run(run_id, status, outcome=)`,
  `list_pipeline_runs(feature_id)`, `create_pipeline_step`,
  `finish_pipeline_step`, `list_pipeline_steps`, `record_proposal`,
  `list_proposals(feature_id=, status=)`, `mark_proposal_materialized`,
  `features_by_status()`, `feature_history(feature_id)` (rows have
  `from_column`/`to_column`/`reason`), `create_card(..., feature_id=)`.
- Scheduler hooks confirmed: `eligibility`, `order_key`,
  `on_card_done`, `on_card_failed` (constructor kwargs + attributes).
- `scheduler_service`: `coordinator_start` runs `recover()` first;
  `system_start`/`system_stop` are idempotent (never 409); status
  payload `{"running", "currentFeatureId"}`; `scheduler_status` has a
  `coordinator` key.
- Endpoint test style (`test_board_api.py`): real ThreadingHTTPServer on
  an ephemeral port, `paths.configure(root=tmpdir, data_dir=tmpdir/data)`,
  `_PATH_ATTRS` tuple for save/restore (must add `"coordinator"`),
  `_request()` helper, `_FakeResult` stand-in.

## Iteration 4 (done so far)

Completed and verified:

- **`ralphman/server.py`**: re-applied the goal-14 routes (the iteration-3
  edits were lost — the routes were absent from the file at the start of
  this iteration): `POST /api/coordinator/start` + `POST /api/system/start`
  in `do_POST`, `DELETE /api/coordinator/stop` + `POST /api/system/stop`
  in `do_DELETE`, and `scheduler_service.get_coordinator().recover()` in
  `main()`. Verified by a live-server probe: `/api/system/start` returns
  200 and starts both components; a second coordinator start returns 409.
- **`ralphman/tests/test_coordinator.py`** (new, 18 tests, ALL PASS):
  `FakeAgentRunner` (scripted responder, records every call's kwargs);
  cases — rollup triggers pipeline + clean round completes the feature
  (steps run in order: lint, docs, consolidation; history transitions
  recorded); findings materialize cards (right feature_id, goal text from
  `GOAL_TEXT_TEMPLATE`, proposals marked `materialized` with card id);
  consolidation binds `(feature_id, run_id)` proposal context +
  consolidation registry; step failure fails the run; round cap →
  `attention` + note + queue blocked; goal failure → flag, flag clears
  automatically when no failed cards remain (attention-status features
  keep the flag); eligibility gating (plain cards always eligible,
  attention/reviewing block the whole queue); FIFO order key; scheduler
  picks the older feature's goal first; crash recovery marks stale runs
  `failed` + flags `attention` (no auto re-run); stopped coordinator does
  not run pipelines, started coordinator resumes; end-to-end scheduler
  hooks drive rollup.
  - Test-authoring notes (settled behaviours discovered while writing):
    `consolidation_registry.TOOLS` is a list of tool SPEC dicts (names are
    `spec["function"]["name"]`); `run_pipeline` returns None unless the
    feature is `reviewing` (a clean round completes it, so the cap test
    re-enters `reviewing` before each round); the cap check fires when
    `round > maxPipelineRounds` (round 3 with cap 2).
- **`ralphman/tests/test_coordinator_api.py`** (new, 5 tests): real
  ThreadingHTTPServer pattern from `test_board_api.py`; `_PATH_ATTRS`
  includes `"coordinator"`; tearDown stops `paths.coordinator`. Cases:
  coordinator start/stop + status keys (409 on double start/stop);
  stopped coordinator does not trigger pipelines, started coordinator
  resumes; system start/stop starts/stops both; system start/stop is
  idempotent (never 409); system start recovers a stale `reviewing`
  feature.
  - STATUS: 2 of 5 pass (coordinator start/stop + status; system start
    recovers stale feature). The three system start/stop tests failed
    with 404 in the unittest run, and one test used
    `paths.get_coordinator()` (wrong — it is `scheduler_service.get_coordinator()`).
    A standalone live-server probe of the SAME routes returned 200, so
    the 404s are test-harness-specific, not route bugs — diagnose next
    iteration (likely: the probe ran against a freshly configured paths
    while the unittest setUp ordering or an import-time module state
    differs; also fix the `paths.get_coordinator` AttributeError).

## Next steps (in order)

1. Fix `test_coordinator_api.py`: replace `paths.get_coordinator()` with
   `scheduler_service.get_coordinator()` (import `scheduler_service`);
   diagnose the 404s on `/api/system/start` + `/api/system/stop` in the
   unittest context (the routes exist and work in a standalone probe —
   check whether `server.py` was reloaded/stale, whether an earlier test
   in the same process left `paths` in a state that changes routing, or
   whether the request URL/method is wrong in those three tests).
2. Update `test_module_split.py`: add `coordinator` to the paths names;
   add `get_coordinator`, `coordinator_start/stop`, `system_start/stop`,
   `system_status`, `coordinator_status_payload` to the scheduler_service
   names.
3. Run the full Python suite (`python run_tests.py --python-only`), fix
   fallout, then commit (goal 14 is otherwise complete: coordinator,
   scheduler integration, server wiring, and tests all exist).
## Iteration 5 (done — goal complete)

Completed and verified:

- **`ralphman/tests/test_coordinator_api.py`** fixed — all 5 tests pass:
  - Root cause of the 404s: the tests used `POST /api/system/stop`, but
    stop is a **DELETE** route (mirrors `/api/scheduler/stop` and
    `/api/coordinator/stop`). The routes were never broken; the earlier
    standalone probe only exercised `POST /api/system/start`.
  - `paths.get_coordinator()` → `scheduler_service.get_coordinator()`
    (import `scheduler_service`).
  - `test_stopped_coordinator_does_not_trigger_pipelines` now injects a
    fake agent runner (replacing `paths.coordinator` directly, per the
    documented test seam) so the pipeline does not spawn real agent
    processes; the fake returns a `FakeResult("complete")` stand-in
    (the runner contract is an object with `.status`, not a string).
- **`ralphman/tests/test_module_split.py`**: added `coordinator` to the
  paths names; new `test_coordinator` (Coordinator, GOAL_TEXT_TEMPLATE,
  RECOVERY_ERROR); scheduler_service names extended with
  `get_coordinator`, `coordinator_status_payload`, `coordinator_start/stop`,
  `system_start/stop`, `system_status`. 10 tests OK.
- **Full Python suite**: `python run_tests.py --python-only` — all suites
  PASS (tests 541 OK, feeder, tools, ralphman, loop 51 OK; total 84s).

All acceptance criteria met:
- Feature review pipeline runs automatically on rollup, loops (capped)
  until a clean round (test_coordinator.py).
- Proposals recorded, materialized as goal cards, auditable
  (goal_proposals rows; test_coordinator.py).
- Failures and cap-exceeded surface as `attention` (tests).
- Plain cards (no feature) behave exactly as before (eligibility test;
  scheduler hooks are no-ops when no coordinator exists).
- Full Python test suite passes.

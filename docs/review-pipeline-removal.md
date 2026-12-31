# Review-pipeline removal — decisions and decomposition

> **Status: the removal has landed.** All goals below (A–F) are
> implemented; this document is kept as the historical plan. Note that
> the stranded-``reviewing`` startup remap resolves to
> ``complete``/``running`` (per D2), not ``attention``.

This document was the authoritative plan for removing the review
pipeline from the system. It records the settled decisions, maps each
removal goal to its concrete modules, and defines the test-deletion
inventory discipline required by `AGENTS.md`.

The review pipeline today: when a feature's cards are all done, the
coordinator rolls the feature up `running -> reviewing` and publishes a
handoff; a dedicated pipeline-consumer thread runs the configured review
steps (via the bounded agent runner) for up to `maxPipelineRounds`
rounds, logging `pipeline_runs` / `pipeline_steps` / `pipeline_events`
rows and goal proposals to board.db; a passing pipeline completes the
feature, a failing one flags it for attention. That entire mechanism is
being removed. The feature lifecycle becomes: all cards done ⇒
`running -> complete`, directly.

---

## 1. Settled decisions

Each decision below is **decided**. Implementation goals must not
re-litigate them; if an implementation detail conflicts with this
document, fix this document first (in a docs-only commit).

### D1 — `reviewing` is removed from the feature status set

- `FEATURE_STATUSES` in `src/ralphman/board/_common.py` becomes
  `("draft", "running", "complete", "attention")`.
- A feature whose cards are all done moves `running -> complete`
  **directly**: no rollup event, no pipeline, no proposal step.
- The completion guard in the coordinator —
  `Coordinator.set_feature_status` refusing `"complete"` over a bad
  latest pipeline run (`src/ralphman/coordinator/feature_state.py`) — is
  **deleted along with the pipeline**. After removal, completing a
  feature is a plain status move with no pipeline precondition.

### D2 — The `reviewing` column disappears from the UI board

- `board-col-reviewing` in `src/ralphman/static/partials/view-board.html`
  and the column list in `src/ralphman/static/js/board.js`
  (`COLUMNS`, the `columns:` map, the grouped map) lose `reviewing`.
- **Stranded rows on live boards**: existing databases may hold
  features whose status is `reviewing` (rows stranded mid-pipeline).
  They are handled by a **startup remap in the coordinator**:
  `reviewing` → `complete` if every card of the feature is done,
  otherwise `reviewing` → `running`. The remap runs once at
  coordinator startup, before the housekeeping thread begins.
- **The remap implementation belongs to the execution-engine removal
  goal** (it is coordinator behavior), not to the UI goal and not to
  the storage goal.

### D3 — A slimmed Coordinator survives

The coordinator package is **not** deleted. It keeps:

- the **attention-flag refresh** (`refresh_attention`,
  `src/ralphman/coordinator/core.py` housekeeping thread),
- the **scheduler eligibility/ordering hooks** — `card_eligible`,
  `queue_blocked`, `feature_order_key` — with `reviewing` dropped from
  the block rules,
- the **watch sweep** (the housekeeping thread's backstop
  `_watch_sweep` invocation).

It loses:

- rollup-to-reviewing (the `set_feature_status(feature_id, "reviewing")`
  transition in `feature_state.py`),
- pipeline execution (`src/ralphman/coordinator/pipeline.py` and its
  wiring in `core.py`),
- `recover()` of stale pipeline runs,
- pipeline publishing (`src/ralphman/coordinator/publishing.py`'s
  publish-pipeline path),
- crash-recovery of `reviewing` features — **replaced** by the
  stranded-status remap of D2.

### D4 — Migrations are append-only; pipeline tables stay

- The `pipeline_runs` / `pipeline_steps` / `pipeline_events` /
  `goal_proposals` tables (board schema **migration 11**,
  `src/ralphman/migrations/board_late_migrations.py`) **stay** in existing
  board.db files, unused. **No migration is edited.**
- A **comment** in `board_late_migrations.py` may note the tables are
  legacy/unused — this lands as part of the storage-removal goal and is
  a comment edit, not a schema edit.

### D5 — Settings: `reviewPipeline` / `maxPipelineRounds` removed, old files must not crash

- Both keys are removed from `src/ralphman/settings/defaults.py` and from
  the validation in `src/ralphman/settings/validation.py` (including
  `validate_review_pipeline` and the layered `resolve_review_pipeline`
  helper).
- **Existing `settings.json` files containing those keys must NOT crash
  validation.** Unknown keys are ignored by `validate_settings`. The
  settings goal must **verify** that tolerance (i.e. confirm
  `validate_settings` ignores unrecognised keys rather than raising)
  and **add/adjust tests** proving a settings file with leftover
  `reviewPipeline` / `maxPipelineRounds` keys validates cleanly.

### D6 — The whole `ralphman/agent/` package is removed

- `ralphman/agent/` (runner, steps, sinks — plus its `tests/`) is
  deleted outright. The survey verified **nothing outside the
  coordinator imports it** (only `coordinator/defaults.py`,
  `coordinator/pipeline.py` and their tests reference it).
- `resolve_shell` in `src/ralphman/loop/state.py` **stays**: its dependency
  is inbound-only (the loop uses it; the agent package did not own it).

### D7 — ProgressStore and the progress_update tool stay

- `src/ralphman/loop/progress_store.py` and the `progress_update` tool are
  **kept** — the loop engine uses them (via `loop/notes.py`,
  `loop/progress_notes.py`, `loop/engine.py`). The review pipeline's
  use of progress records is incidental; the machinery is loop
  infrastructure.

### D8 — board_search FTS stops indexing pipeline data

- `src/ralphman/board/search.py` stops indexing pipeline step errors
  (`pipeline_steps.error`) and proposal titles (`goal_proposals`) —
  search source `pipeline` disappears entirely.
- The `pipeline_events` transcript was **never indexed** (deliberate
  today, stays unindexed — the question simply stops existing).
- The FTS rebuild logic that reads the pipeline tables goes with the
  source. Note: existing FTS index rows with source `pipeline` are
  cleaned on the next rebuild; no schema change is needed (D4).

---

## 2. Decomposition — remaining goals and their module scope

The remaining removal work is decomposed into six goals. Each goal lists
its modules so its scope is unambiguous; a module appears in at most
one goal (except where a note says otherwise).

### Goal A — Execution engine (coordinator, agent package, consumer thread)

Removes the pipeline's runtime:

- `src/ralphman/coordinator/pipeline.py` — deleted.
- `src/ralphman/coordinator/core.py` — strip pipeline wiring
  (`agent_runner`, `settings_provider` per-run reads, handoff
  consumption); keep D3's survivors (attention refresh, scheduler
  hooks, watch sweep).
- `src/ralphman/coordinator/feature_state.py` — remove rollup-to-reviewing
  (D1) and the completion guard (D1); all-cards-done transitions
  straight to `complete`; **implement the startup stranded-status
  remap** (D2).
- `src/ralphman/coordinator/defaults.py`, `constants.py`, `__init__.py` —
  strip pipeline defaults/exports.
- `src/ralphman/coordinator/publishing.py` — remove the
  publish-pipeline/review-publishing path; the module itself survives
  only to the extent non-pipeline publishing remains (verify at
  implementation time; if nothing else lives there, delete).
- `src/ralphman/coordinator/health.py` — strip pipeline-consumer health
  reporting.
- `ralphman/agent/` — **entire package deleted** (D6):
  `runner.py`, `steps.py`, `sinks.py`, `tests/`.
- `ralphman/pipeline_consumer.py` — deleted; `paths.py`
  (`pipeline_consumer` global and its reset), `consumer_loop.py`,
  `server.py` (pipeline-consumer start, interrupted-run marking),
  `scheduler_service/` (pipeline consumer construction/getter),
  `threaded_service.py` and `watch_dispatcher/core.py` references.
- `src/ralphman/events_log/constants.py`, `src/ralphman/events_log/contract.py`
  — remove `pipeline.finished` / `pipeline.interrupted` topics and
  payloads; `watch_dispatcher/` topic lists.
- `ralphman/scheduler*.py` — drop `reviewing` from any block rules /
  ordering references (with D3's hook changes).

Tests (deleted in this goal): `src/ralphman/tests/`
`test_consumer_shutdown_pipeline.py`, `test_coordinator_rollup.py`,
`test_coordinator_recovery.py`, `test_coordinator_progress_record.py`,
`test_pipeline_consumer_health.py`, `test_agent_sinks.py`,
`ralphman/agent/tests/*`, plus pipeline/coordinator-rollback sections
of `coordinator_helpers.py` and `consumer_shutdown_helpers.py`
(rework, not delete, the parts the surviving coordinator tests need).
`test_coordinator_api.py`, `test_coordinator_health.py`,
`test_coordinator_scheduling.py`, `test_coordinator_publishing.py`,
`test_coordinator_session_identity.py` are **trimmed** (delete only
their pipeline-specific cases), not deleted wholesale.

### Goal B — Storage / events / API

Removes the pipeline's persistence and HTTP surface:

- `src/ralphman/board_api/pipeline.py` — deleted; the read-only pipeline
  views and `_publish_pipeline` / `_feature_pipeline_payload` /
  `_pipeline_proposal_payload` re-exports in `board_api/__init__.py`.
- `src/ralphman/board_api/routes.py`, `_common.py`, `features.py` — strip
  pipeline route registrations and payloads.
- `src/ralphman/board/features.py` — remove pipeline-table access; keep
  the comment cleanup (its `ralphman.agent.sinks.PipelineEventSink`
  reference is a comment only).
- `src/ralphman/migrations/board_late_migrations.py` — **comment-only**
  edit per D4 (tables legacy/unused). No schema edit; `board_migrations.py`
  / `board_core_migrations.py` / `board_schema_migrations.py` /
  `goal_migrations.py` docstring mentions may be adjusted comment-only.
- `ralphman/events_api.py`, `ralphman/goals_api.py` — pipeline topic /
  proposal endpoints (with A's contract removal).

Tests (deleted): `test_pipeline_api.py`, pipeline sections of
`test_board_feature_search.py`/feature-dialog fixtures where they exist
in this layer, `test_events_api.py` / `test_events_contract.py` /
`test_events_log.py` pipeline cases (trim, per inventory).

### Goal C — Tools / registries

- Remove the review-pipeline step/tool registry entries and any
  `propose_goal`-style consolidation tool registration that exists only
  for the pipeline (survey at implementation time; `ask_agent_templates.py`
  mentions pipeline only if the survey shows it).
- `src/ralphman/board/search.py` — **D8**: drop the `pipeline` source
  (`_index_pipeline` and its call site).

Tests (deleted/trimmed): pipeline-source cases in `test_board_search.py`.

### Goal D — Settings

- `src/ralphman/settings/defaults.py` — remove `reviewPipeline` /
  `maxPipelineRounds` (D5).
- `src/ralphman/settings/validation.py` — remove the keys,
  `validate_review_pipeline`, `resolve_review_pipeline` (D5); verify
  `validate_settings` ignores unknown keys and add the leftover-keys
  tests.
- `src/ralphman/loop/settings.py` — pipeline key pass-through, if any.
- `src/ralphman/tests/settings/test_settings_parity.py` — `ChannelParityTest`
  comments reference the pipeline keys; update.

Tests (deleted/trimmed): pipeline validation cases in
`test_settings_validation.py`, `test_settings_defaults.py`,
`test_settings_persistence.py`; **added**: unknown-key tolerance test
(D5).

### Goal E — UI

- `src/ralphman/static/partials/view-board.html` — remove `board-col-reviewing`
  (D2); pipeline tab/section markup (`feature-pipeline`,
  `feature-tab-pipeline` in `board.js`).
- `src/ralphman/static/js/board.js` — `COLUMNS`, column map, grouped map
  lose `reviewing`; pipeline module wiring removed.
- `src/ralphman/static/js/board-pipeline.js` — deleted.
- `src/ralphman/static/js/api.js`, `board-feature-dialog.js`,
  `board-goal-dialog.js`, `board-helpers.js`, `dom.js`, `events.js`,
  `format.js`, `log-renderer.js`, `runs.js`, `settings.js`
  (pipeline fields/editor), `tool-bubble.js` — strip pipeline
  references.
- `src/ralphman/static/partials/view-settings.html`, `foot.html` —
  pipeline settings markup.
- `src/ralphman/static/css/board.css`, `forms.css`, `runs.css` — pipeline
  / reviewing-column styles.

Tests (deleted): `src/ralphman/tests/board-pipeline.test.js`; pipeline
sections of `settings.test.js`, `board-render.test.js`,
`board-feature-dialog.test.js`, `events-view.test.js`, `css.test.js`,
`board-fixtures.js`, `load.js` (trim per inventory).

### Goal F — Docs / prompts

- `src/ralphman/coordinator/core.py` module docstring pipeline description
  (land with A if the file survives, else here).
- `src/ralphman/board/__init__.py` docstring pipeline/search descriptions.
- `ralphman/consumer_loop.py` module docstring.
- `docs/board-flow.md` — the review-pipeline flow diagram/sections.
- `AGENTS.md` / `docs/writing-goals.md` — pipeline references, if any.
- Loop prompt defaults / `ask_agent_templates.py` prompt text, if any
  mention the review pipeline.

---

## 3. Test-deletion inventory approach (required per goal commit)

`AGENTS.md` forbids deleting tests without proof. Each removal goal's
commit message must **itemize its deleted tests**:

1. For every deleted test file: name the file, state the feature it
   covers, and state why it dies **with** the feature (e.g. "the file
   exercises `coordinator/pipeline.py`, which this commit deletes; no
   non-pipeline scenario lives in it").
2. For every test method trimmed from a surviving file: name the class
   and method, and the same feature-linked justification.
3. For every test **moved**: name source and destination modules with
   the cohesion justification `AGENTS.md` requires.
4. Coverage lost with the feature is **not** replaced — the behavior
   is gone, so its tests must die with it. What may not happen is a
   test dying for any other reason (red suite, convenience, line count).
5. Before the goal's commit: run the full suite; the only failures
   allowed are none.

---

## 4. Verification checklist (for the final removal goal / completion)

- [ ] `FEATURE_STATUSES == ("draft", "running", "complete", "attention")`.
- [ ] All-cards-done features move `running -> complete` directly; no
      `reviewing` transition exists anywhere in production code.
- [ ] Startup remap moves stranded `reviewing` features to
      `complete`/`running` (D2), covered by a step-up test.
- [ ] Slimmed coordinator passes its surviving tests (attention
      refresh, scheduler hooks, watch sweep).
- [ ] Old settings.json with `reviewPipeline` / `maxPipelineRounds`
      validates without error (D5).
- [ ] Migration 11 untouched; comment-only note present (D4).
- [ ] board_search has no `pipeline` source; FTS rebuild works on a DB
      that still contains the legacy tables (D8).
- [ ] No `ralphman/agent` import remains; `resolve_shell` still lives
      in `loop/state.py` (D6).
- [ ] UI board renders four feature columns; no `reviewing` markup.
- [ ] Full test suite green; every removal commit carries its
      test-deletion inventory (§3).
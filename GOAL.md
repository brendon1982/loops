# Goal 14: Feature coordinator

Build the feature coordinator: the component that drives the feature
lifecycle — rollup of goal completion, review pipeline execution,
proposal materialization, round caps, and the attention flag. This
is the brain of the feature-level work; goals 10-13 are its
primitives.

Depends on: goals 10, 12, 13.

## Context — the existing patterns to copy

- `ralphman/scheduler.py`: the goal scheduler — single worker, poll
  loop, lifecycle application, crash recovery. The coordinator is a
  sibling component, NOT a rewrite of the scheduler. It shares the
  single-worker constraint: pipeline runs happen when no goal loop is
  in flight (coordinate via the scheduler's state or a shared lock;
  document the chosen mechanism).
- `ralphman/scheduler_service.py`: how the server wires the
  scheduler (store, runner, threads, shutdown). The coordinator is
  wired the same way (daemon thread or scheduler-internal hook —
  pick one, document it).
- `ralphman/loop/engine.py` + goal 13's runner: review steps and
  consolidation are agent runs.
- `tools/core.py`: the `propose_goal` tool registration pattern
  (spec, dispatch, label) — but registered ONLY in the
  consolidation agent's registry (a variant of the review registry
  plus `propose_goal`).

## What to build

1. **Coordinator module** (e.g. `ralphman/coordinator.py`):
   - **Rollup detection**: when all of a feature's goal cards are
     `done` (and the feature is `running`), move the feature to
     `reviewing` and trigger a pipeline run. **Settled: hook the
     scheduler's result application (`_apply_result`)** so rollup is
     immediate — no polling.
   - **Pipeline run execution**: for round N of the feature, run
     each configured review step in order via the agent runner
     (goal 13), logging runs/steps/events to board.db. Then run the
     consolidation agent (review registry + `propose_goal`).
   - **`propose_goal` tool**: the consolidation agent calls it with
     `(title, body, rationale)`; it inserts a `goal_proposals` row
     (status `proposed`) bound to the feature and current run. The
     agent never sees the board.
   - **Materialization**: after consolidation, materialize all
     `proposed` proposals as goal cards (`feature_id` set, column
     `todo`, goal text from title/body/rationale); mark proposals
     `materialized` with the card id. Zero proposals → feature
     `complete`.
   - **Round cap**: `maxPipelineRounds` exceeded with findings still
     present → feature `attention` (needs_attention flag), stop
     running rounds.
   - **Goal failure handling**: when a goal card fails (scheduler
     moves it to `failed`), set the feature's `needs_attention`
     flag; the feature stays in `wip`. **Settled: the flag clears
     automatically when no `failed` cards remain for the feature**
     (the user resolves by moving/re-running the failed card; no
     manual flag-clearing action is required).
   - **Feature status transitions**: `draft → running` (when its
     first goal is created or the user starts it), `running →
     reviewing` (rollup), `reviewing → running` (proposals
     materialized) or `reviewing → complete` (clean round),
     `→ attention` (cap or failure). Record transitions in history.

2. **Scheduler integration**:
   - Goal eligibility: a goal card is eligible when its feature is
     `running` (features without `feature_id` remain eligible as
     today — plain cards keep working).
   - **Feature ordering (settled): FIFO by feature position.** The
     scheduler picks the lowest-position eligible goal, but goals of
     older features (lower feature position) are preferred over
     goals of newer features — i.e. a feature's goals are worked
     through before the next feature's goals start. No cross-feature
     `depends_on` links are needed; ordering is a scheduler
     eligibility rule, not a link. (Exact rule: among eligible
     goals, prefer the goal whose feature has the lowest position;
     within a feature, prefer the lowest-position goal.)
   - **Halt on failure (settled): a feature in `attention` blocks the
     whole queue.** While any feature has the needs_attention flag
     (e.g. a failed goal card), no other feature's goals run — the
     scheduler stays idle, like the existing all-blocked case. Rationale:
     everything shares one repo/branch today, so a failed goal leaves
     the working tree in an unknown state; starting the next feature
     on top of it would be chaos. When the user resolves the failed
     card and the flag clears, the queue resumes. (Worktree era:
     revisit — with per-feature isolation, blocking can become
     per-feature instead of queue-wide.)
   - **Queue barrier during review (settled): a feature in
     `reviewing` blocks the queue too.** When feature A's last goal
     completes, feature A enters `reviewing` and its pipeline runs
     immediately (the worker is free — the pipeline owns it until
     materialization). While feature A is `reviewing`, no other
     feature's goals are eligible: the scheduler stays idle rather
     than jumping ahead to feature B. Rationale: (1) strict per-feature
     sequencing — review findings must land before the next feature
     starts on the same branch; (2) safety — review agents carry the
     loop's full tool set (write/edit/run_command) and must not mutate
     the repo while a goal loop runs on it. When the pipeline
     finishes: findings materialize → feature A returns to `running`
     (its new goals run first, per FIFO); clean round → `complete`
     and the queue advances to the next feature.
   - The coordinator does not run goal loops; it only creates cards
     and changes feature state.

3. **Server wiring**: start/stop the coordinator with the server
   (like the scheduler), **plus user-facing control**:
   - `POST /api/coordinator/start` and `DELETE /api/coordinator/stop`
     endpoints, and the coordinator's running state in
     `/api/scheduler/status` (or a sibling status endpoint).
   - **System-level control (settled)**: a `POST /api/system/start`
     and `POST /api/system/stop` endpoint that starts/stops the goal
     scheduler and the coordinator together — the UI's single
     "Start work / Stop work" button calls this and never reasons
     about individual components. The individual scheduler and
     coordinator endpoints remain for finer control but are not
     surfaced as separate UI switches.
   - Stopped coordinator: goal loops still run (the scheduler is
     independent), but no rollup detection, no pipeline triggering,
     no materialization. Started: the coordinator resumes watching
     feature state.
   - Crash recovery: a feature left in
   `reviewing` at startup (its pipeline run died with the process) →
   **settled: mark the in-flight run `failed` and flag the feature
   `attention` with an explanatory note — the user decides whether to
   re-run.** Do not auto-re-run a partial pipeline.

4. **Tests** (mirror `test_scheduler.py` style — fake runner, fake
   store where useful):
   - Rollup triggers a pipeline run; clean round completes the
     feature; findings materialize goals and return the feature to
     `running`.
   - Round cap → attention. Goal failure → attention flag; flag
     clears automatically when no failed cards remain.
   - `propose_goal` writes proposals; materialization creates cards
     with the right feature_id and goal text.
   - Eligibility gating by feature status.
   - Crash recovery: a feature left in `reviewing` at startup gets
     its run marked failed and the feature flagged `attention`
     (no auto re-run).
   - Coordinator start/stop endpoints: stopped coordinator does not
     trigger pipelines or materialize; started coordinator resumes.
   - System start/stop endpoint: starts/stops scheduler + coordinator
     together; status reflects both.

## Acceptance criteria

- [ ] A feature with goals runs its review pipeline automatically
      when all goals complete, and loops (capped) until a clean
      round.
- [ ] Proposals are recorded, materialized as goal cards, and
      auditable before/after materialization.
- [ ] Failures and cap-exceeded conditions surface as `attention`.
- [ ] Plain cards (no feature) behave exactly as before.
- [ ] The full Python test suite passes.

# Investigation: Feature-level work + review pipeline

Status: DESIGN SETTLED (decisions recorded 2026-12-10). Implementation
goals live in `goals/10-*.md` .. `goals/16-*.md`.
Supersedes the "multi-goal per card" idea from chat: the unit of work
moves up a level, and loops never see the board.

## Vision

1. Chat with the bot (board tools) to accomplish a big chunk of work —
   a **feature**. When happy, the bot logs the feature and decomposes
   it into goals. Manual creation in the UI is removed; the chat bot
   is the only creator. The user can **edit** everything afterwards
   (feature level down to goal level) via dialogs.
2. The **goal scheduler runs the goals** until all complete
   successfully.
3. Then a **review pipeline** runs: a configurable sequence of agent
   reviews (architecture, code review, ...). Each step is a bounded
   agent call (the loop's tool set + a step-specific system prompt)
   that produces feedback.
4. A **consolidation agent** turns the feedback into proposed goals
   via a specialized `propose_goal` tool (record-then-materialize).
   Materialized goals are queued onto the feature; the scheduler runs
   them.
5. Loop until a pipeline round produces **no findings** and all goals
   are done → feature **complete** (auto-complete for now; merge-back
   semantics are deferred to the worktree era).
6. All pipeline data (per-step feedback, proposals, outcomes) is
   **logged against the feature** in board.db.

Hard constraint: **goal loops never see the board** (already true —
board tools are chat-registry only; keep it that way). Review and
consolidation agents also never get board tools; consolidation uses
the specialized `propose_goal` tool instead.

## Vocabulary (settled)

- **Feature** — the unit of work. A container of goals. Has a
  lifecycle state. Rendered as the card on the features board.
- **Goal (card)** — the unit the goal scheduler runs. One card = one
  loop run = one goal DB. Unchanged from today.
- **Review pipeline** — a *definition*: the configured sequence of
  review steps plus a final consolidation step. Global setting to
  start, structured so per-feature overrides can slot in later.
- **Review step** — one bounded agent call: step-specific system
  prompt + tool set, producing feedback. Not a goal loop.
- **Pipeline run** — one *execution* of the pipeline against a
  feature. Contains one row per review step plus the consolidation.
- **Feature coordinator** — the component that watches feature
  states, triggers pipeline runs, materializes proposed goals into
  cards, and moves the feature on (`running` / `complete` /
  `attention`).

The coordinator and the goal scheduler interact only at the
boundaries: coordinator → scheduler (creates goal cards in todo),
scheduler → coordinator (goal completion rollup).

## Settled decisions

| # | Question | Decision |
|---|----------|----------|
| 1 | Feature storage | **Entirely in board.db** (no per-feature DB). `features` table + `cards.feature_id` hard FK. Feature search via the existing FTS index. Pipeline data (runs, steps, proposals) also in board.db. Goal DBs stay separate (hot path). |
| 2 | Feature↔goal relation | **Hard FK** (`cards.feature_id`). |
| 3 | Review agent tools | **The loop's tool set** (core tools incl. run_command; no board tools, no progress_update). Read-only catalogues would force excluding run_command and weaken reviewers; write access is a prompt-level policy constraint, everything is logged. |
| 4 | Consolidation output | **Specialized `propose_goal` tool**, record-then-materialize: the agent records proposals; the coordinator materializes them as cards (auditable, editable, dedupe-able before they become cards). |
| 5 | Scheduling | Single worker for now. Future: **worktree per feature** → parallelism per feature, not interleaving. Design must not hard-code a single workspace. |
| 6 | Goal failure | Only the **failed goal card** moves to `failed`. The feature stays in `wip` with an **attention flag** (no new column). Human-in-the-loop notification. The flag **clears automatically** when no `failed` cards remain for the feature. |
| 7 | Round cap | Cap hit with findings still present → feature goes to **attention**. |
| 8 | Completion | **Auto-complete** on a clean round. Merge-back semantics deferred (worktree era). |
| 9 | Decomposition | **Chat bot only**, in-conversation. No separate decomposition agent for now. |
| 10 | Pipeline config | **Global** setting (JSON), editable in the settings UI. Structured for easy per-feature layering later (settings JSON → workspace → per-feature, like other settings channels). |
| 11 | Board rendering | **Features board**: columns hold features; goals render as a nested list inside the feature card / detail dialog. Failed column shows features needing attention (flag visible), with the failed goal inside. |
| 14 | Feature deletion | **Cascade for non-done child cards** (goal DBs removed); done cards kept (history survives — append-only log). A running feature is stopped/cancelled before deletion. |
| 15 | Feature stop / wip moves | A feature with a running goal loop shows a **Stop button**; drag out of `wip` is blocked while a loop is in flight, allowed after the stop lands. |
| 16 | Crash recovery (pipeline) | A feature left in `reviewing` at startup: mark the in-flight run `failed`, flag the feature `attention` — **no auto re-run**; the user decides. |
| 17 | Rollup hook | **Hook the scheduler's `_apply_result`** (immediate rollup, no polling). |
| 18 | System control | **One "Start work / Stop work" switch** in the UI; what it starts/stops under the hood (scheduler + coordinator) is transparent to the UI via a system-level endpoint. Individual endpoints remain underneath but are not separate UI switches. Queue work via the chat bot, start work when ready. |
| 19 | Feature ordering | **Feature-level FIFO by position** (oldest feature's goals first); no cross-feature goal dependencies. |
| 20 | Failure blocking | **Halt the whole queue on attention**: a feature needing attention blocks all other features' goals (single shared repo/branch today — a failed goal leaves the tree in an unknown state). Revisit in the worktree era (per-feature blocking). |
| 21 | Review barrier | **A feature in `reviewing` blocks the queue**: its pipeline runs immediately (owns the worker) and no other feature's goals start until materialization/complete. Strict per-feature sequencing + review agents must not mutate the repo concurrently with a goal loop. |
| 12 | UI layout | **Board is the centerpiece**: full-width board; details open via dialogs (click/drag/buttons), not a side pane. |
| 13 | Manual creation | **Removed from the UI.** Chat bot creates features and goals; user edits via dialogs afterwards. |

## Architecture sketch

### board.db additions (migration, append-only)

- `features`: `id, title, description, status (draft|running|reviewing|
  complete|attention), position, needs_attention INTEGER DEFAULT 0,
  worktree_path TEXT (future, nullable), created, updated`.
- `cards.feature_id TEXT` (nullable FK; existing cards unaffected).
- `pipeline_runs`: `id, feature_id, round INTEGER, status, started,
  finished, outcome`.
- `pipeline_steps`: `id, run_id, name, system_prompt_snapshot, status,
  started, finished, tokens, steps, error`.
- `pipeline_events`: `seq, run_id, step_id, iteration, kind, step,
  payload, created` — full transcripts, same shape as goal events
  (log exporter / SSE can be reused later).
- `goal_proposals`: `id, feature_id, run_id, title, body, rationale,
  status (proposed|materialized|rejected), created, materialized_card_id`.

FTS: extend the search index with a `feature` source (title +
description), same manual-sync pattern as goal text.

### Feature coordinator (new module, e.g. `ralphman/coordinator.py`)

- Watches goal completions (rollup): all of a feature's goals done →
  feature `reviewing`, trigger a pipeline run.
- Runs the pipeline: review steps in order (bounded agent runs), then
  consolidation. Logs everything to the pipeline tables.
- Materializes `proposed` proposals as goal cards (`feature_id` set,
  column `todo`); zero proposals → feature `complete`.
- Round cap (setting, default e.g. 5): exceeded with findings →
  `attention`.
- Goal failure: card → `failed` (existing scheduler rule); coordinator
  sets the feature's `needs_attention` flag; feature stays `wip`.
- Shares the single-worker constraint with the scheduler initially
  (pipeline runs when no goal loop is in flight).

### Review/consolidation agent runner

Generalise the loop engine rather than forking: a bounded single-shot
agent run (no promise tags, no progress record, step/iteration caps)
reusing the chat client, tool core, event sink, cancel-event and shell
plumbing. New registry: core tools only (no board, no
progress_update) + `propose_goal` for consolidation only.

### Settings

`reviewPipeline` in `ralphman/settings.py` DEFAULTS: JSON array of
steps (`name`, `systemPrompt`, optional `model`, `maxIterations`,
`maxSteps`) + `maxPipelineRounds`. Validation in Python; editable in
the settings UI (structured editor: add/remove/reorder steps). Layered
resolution (global → workspace → per-feature) designed in but only
the global layer implemented.

### Chat tools

New board tools (chat registry only): `feature_create`,
`feature_list`, `feature_read`, `feature_update`, `feature_delete`,
`feature_propose` (decomposition helper is optional sugar — the bot
can also just create goal cards with `feature_id`). `board_create`
gains an optional `feature_id`. `board_search`/`board_query` cover
feature search once indexed.

### UI

- Board view refactored: full-width features board; feature cards
  draggable between columns; goals nested inside.
- Dialogs: feature detail (edit title/description, goal list,
  pipeline runs + step feedback, proposals), goal detail (existing
  event view, moved into a dialog).
- Settings: review pipeline editor.
- Manual create buttons removed.

## Goal breakdown (goals/ folder)

Sized for the 10-iteration / 50-tool-call loop budget. Each goal is
additive and testable against existing conventions (migrations
step-up, scheduler tests, JS test harness).

1. `10-features-schema-and-store.md` — features table, cards FK,
   store CRUD + rollup queries, FTS feature source, tests.
2. `11-features-api-and-chat-tools.md` — REST endpoints, SSE, chat
   tools (feature_create/list/read/update/delete, board_create
   feature_id), tests.
3. `12-review-pipeline-settings.md` — reviewPipeline +
   maxPipelineRounds settings, validation, settings UI editor,
   layered-resolution scaffolding, tests.
4. `13-agent-runner.md` — generalised bounded agent run (review
   registry: core tools only), pipeline tables migration, event
   logging, tests.
5. `14-feature-coordinator.md` — coordinator: rollup, pipeline
   triggering, propose_goal tool + record-then-materialize, round
   cap, attention flag, scheduler integration, tests.
6. `15-features-board-ui.md` — board refactor: features as cards,
   nested goals, dialogs (feature + goal detail/edit), manual create
   removed, tests.
7. `16-pipeline-ui.md` — pipeline runs/steps/proposals rendering in
   the feature dialog, live updates, tests.

Dependency notes: 10 → 11 → 15 → 16; 12 → 13 → 14; 14 depends on
10/12/13. Goals 10-11 and 12 can proceed in parallel. Each goal is
sized for the 10-iteration / 50-tool-call loop budget.

## Open items (deferred, not in scope now)

- Worktree per feature + merge-back semantics (one-shot agent call
  vs. goal — undecided by design).
- Per-feature pipeline overrides (scaffolding only).
- Multi-worker scheduler (one loop per feature worktree).
- Proposal dedupe heuristics beyond exact-title matching.

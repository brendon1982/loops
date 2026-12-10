# Goal 13: Agent runner and pipeline storage

Build the bounded single-shot agent runner used by review steps, and
the pipeline storage tables in board.db. This goal produces the
mechanism; the coordinator that drives it (goal 14) comes next.

Depends on: goal 12 (pipeline settings — the runner reads step
config).

## Context — the existing patterns to copy

- `ralphman/loop/engine.py`: `run_loop` — injectable `chat` client,
  `sink`, `settings`, `cancel_event`, shell plumbing, iteration/step
  caps, stuck detection. The agent runner is a *sibling*, not a fork:
  generalise where cheap (shared helpers), keep the promise-tag and
  progress-record logic out of the runner.
- `ralphman/loop/api.py`: the OpenAI-compatible chat client.
- `tools/core.py` + registries: build a **review registry** — core
  tools only (run_command, read_file, write_file, edit_file); no
  board tools, no progress_update. Follow `loop_registry_v2.py` as
  the template.
- `ralphman/loop/sinks.py`: `SqliteEventSink` — the pipeline event
  sink writes to board.db pipeline tables (new sink or a parameter
  variant; keep the goal-DB sink untouched).
- `ralphman/migrations/board_migrations.py`: append-only migrations.

## What to build

1. **Migration (board schema)** — pipeline tables:
   - `pipeline_runs`: `id INTEGER PRIMARY KEY AUTOINCREMENT,
     feature_id TEXT NOT NULL, round INTEGER NOT NULL, status TEXT,
     started REAL, finished REAL, outcome TEXT`.
   - `pipeline_steps`: `id INTEGER PRIMARY KEY AUTOINCREMENT,
     run_id INTEGER NOT NULL, name TEXT NOT NULL,
     system_prompt TEXT NOT NULL` (snapshot of the step config at run
     time), `status TEXT, started REAL, finished REAL, tokens
     INTEGER, steps INTEGER, error TEXT`.
   - `pipeline_events`: `seq INTEGER PRIMARY KEY AUTOINCREMENT,
     run_id INTEGER NOT NULL, step_id INTEGER, iteration INTEGER,
     kind TEXT, step INTEGER, payload TEXT, created REAL` — same
     event shape as goal events.
   - `goal_proposals`: `id INTEGER PRIMARY KEY AUTOINCREMENT,
     feature_id TEXT NOT NULL, run_id INTEGER NOT NULL, title TEXT
     NOT NULL, body TEXT NOT NULL DEFAULT '', rationale TEXT NOT
     NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'proposed'`
     (`proposed|materialized|rejected`), `created REAL,
     materialized_card_id TEXT`.
   - Indexes on feature_id and run_id.

2. **Review registry** (`tools/review_registry.py` or similar):
   core tools only; `execute_tool` / `tool_metadata` built from it
   exactly like the other registries. No board tools, no
   progress_update. (The `propose_goal` tool for consolidation is
   added in goal 14 — keep this registry pure.)

3. **Agent runner** (e.g. `ralphman/agent/runner.py` or
   `ralphman/loop/agent_runner.py` — pick a home and document it):
   - `run_agent(goal_text, instructions, tools_registry, sink,
     settings, cancel_event, ...)` — bounded run: iteration/step caps
     from the step config, no promise tags, no progress record, no
     stuck-note machinery beyond what is cheap to reuse.
   - Returns a result object (status complete/failed/stopped, final
     text, error) shaped like `LoopResult` so callers treat both
     uniformly.
   - Reuses the chat client, shell detection, and cancel-event
     polling from the loop package; extract shared helpers rather
     than duplicating.
   - Emits events (system prompt, model messages, tool calls/results,
     completion) through the sink.

4. **Pipeline event sink**: writes events to `pipeline_events`
   (board.db), mirroring `SqliteEventSink`'s idempotency and shape.

5. **Tests**:
   - Migration step-up tests.
   - Runner: fake chat client — completes on stop, honours caps,
     cancellation, event emission, error paths (mirror the loop
     engine's test style).
   - Registry: review registry exposes exactly the core tools.

## Acceptance criteria

- [ ] Pipeline tables exist via append-only migration; step-up tests
      pass.
- [ ] A bounded agent run works end-to-end with a fake chat client,
      logging events to board.db.
- [ ] The review registry contains only the four core tools.
- [ ] The full Python test suite passes.

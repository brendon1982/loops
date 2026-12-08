# Plan: SQLite-backed Kanban board + in-server scheduler

Status: approved 2026-12-08. This is the master plan; the implementation is
broken into goal files in the `goals/` folder for the feeder/loop workflow.

## Architecture overview

```
RalphMan server (single process)
├── Board store        data/board.db            (catalogue: cards, columns, ordering)
├── Goal stores        data/goals/goal-<id>.db   (one per card: goal text, iterations, events)
├── Scheduler thread   pulls from to-do, manages loop lifecycle
├── Loop engine        new loop (ralph2), runs in a thread, writes events to SQLite
├── Log exporter       syncs SQLite events → .ralph/<run-id>/*.jsonl (filesystem archive)
└── SSE bus            live updates to the Board view (reuses events.py)

Untouched: ralph_feeder.py, goals/ folder, ralph/ package (disaster-recovery manual loop)
```

**SQLite is the source of truth.** The loop writes events only to the goal's
DB; the filesystem `.ralph/` tree becomes a derived artifact produced by the
exporter. The existing Logs view keeps reading the filesystem (file dates are
preserved), and the new Board view reads SQLite exclusively.

## Phase 1 — Storage layer

**`ralphman/board_migrations.py`** — two new schemas registered with
`migrations.py`, following the chats conventions exactly (append-only,
forward-only, step-up tests):

- **"board"** (`data/board.db`):
  - `card_history`: append-only log of every card movement and state
    change — `id`, `card_id`, `from_column`, `to_column`, `reason`
    (`create|user|scheduler|recovery|stop`), `exit_status`, `error`,
    `created`. Written by the board store on every move; never updated or
    deleted; survives card deletion.
  - `cards`: `id`, `title`, `description`, `column`
    (`backlog|todo|wip|done|failed`), `position` (REAL, so reordering is a
    cheap midpoint insert without renumbering), `workspace`, `instance`
    (multi-loop groundwork), `goal_db` (path to the per-goal DB), `created`,
    `updated`, `started_at`, `finished_at`, `exit_status`, `error`.
- **"goal"** (`data/goals/goal-<id>.db`):
  - `goal`: the goal text (title/body/prompt), editable while in backlog.
  - `iterations`: one row per loop iteration (number, status, started/finished,
    token/step counts).
  - `events`: `seq`, `iteration`, `kind`, `step`, `payload` (JSON), `created`
    — the chat-style event stream.
  - `exported`: high-water mark of events already flushed to the filesystem
    (makes the exporter idempotent).

**`ralphman/board.py`** — store module mirroring `chats.py`: create/read/update/
delete cards, move between columns, reorder within a column, lazily create the
per-goal DB when a card is created.

## Phase 2 — New loop engine (`ralph2/`)

A fresh loop package built from what we learned in `ralph/`, with two key
differences:

- **Event sink interface**: the engine emits events (iteration start, model
  message, tool call, tool result, duplicate-ladder warnings, progress notes,
  completion/blocked) to a sink. The production sink writes to the goal's
  SQLite DB; tests can use an in-memory sink. No filesystem writes from the
  engine at all.
- **Reuses** `tools/` (registry, run_command, read/write/edit_file), prompt
  construction, and the duplicate-detection ladder from `ralph/` — imported,
  not copied, so fixes benefit both loops.

Lifecycle contract with the scheduler:
- Exit status `complete` → card moves to **done**.
- Exit status `failed` (error, max iterations, blocked) → card moves to
  **failed**.
- **User stop** → the loop thread observes a cancellation flag between steps,
  terminates its child tool processes, and the card moves to **failed**. The
  scheduler then picks the next to-do card.

## Phase 3 — Scheduler (in-server thread)

**`ralphman/scheduler.py`**:

- Runs as a daemon thread inside the server, started/stopped via API (like the
  feeder's start/stop, but no subprocess — nothing to orphan).
- Single-loop for now: polls the to-do column, picks the card with the lowest
  `position`, moves it to **wip**, spawns the loop engine in a thread, waits
  for it, applies the lifecycle rules above, then takes the next card.
- **Server shutdown**: the server stops the scheduler, signals the running
  loop thread, and kills any tool subprocesses it spawned (process-group
  tracking, same discipline as the feeder's pid handling). No orphans.
- **Crash recovery**: on server start, any card left in **wip** (its loop died
  with the process) is moved to **failed** with an explanatory error, so state
  never silently rots.
- Multi-loop later = N scheduler threads keyed by `workspace`/`instance`; the
  columns already carry those values.

## Phase 4 — API + SSE

New endpoints in `server.py`:

| Method | Path | Purpose |
|--------|------|---------|
| GET | /api/board | All cards grouped by column, in position order |
| POST | /api/board/cards | Create a card (backlog) + its goal DB |
| GET/PUT/DELETE | /api/board/cards/<id> | Read / edit / delete a card |
| POST | /api/board/cards/<id>/move | Change column and/or position |
| POST | /api/board/cards/<id>/stop | Stop the running loop → failed |
| GET | /api/board/cards/<id>/events | Event stream from the goal DB (paged) |
| GET | /api/board/cards/<id>/history | Full movement history for a card |
| GET | /api/board/history | Board-wide movement history (newest first, paged) |
| GET | /api/scheduler/status | Running? current card? |
| POST/DELETE | /api/scheduler/start / stop | Scheduler lifecycle |

SSE: extend `events.py` usage with board-scoped channels (`board`,
`card-<id>`) so the Board view gets live card moves and the card detail gets
live events — the same plumbing the chat uses.

## Phase 5 — Board UI

New **Board** view in the side menu:

- Five columns (backlog, to-do, wip, done, failed) rendered as a Kanban grid.
  Cards draggable between columns and reorderable within to-do (position
  updates via the move endpoint). Backlog cards are fully editable (title,
  description, goal text); wip/done/failed cards are read-only.
- **Card detail panel**: chat-style rendering of the goal's events from
  SQLite — collapsible tool-call bubbles, thinking indicator, live SSE append,
  dedupe by `seq`. Powered entirely by the goal DB, never the filesystem.
  A **History** section/tab shows the card's full movement history (column
  transitions, who/why moved it, exit status, error) from `card_history`.
- Scheduler controls (start/stop) and a per-card Stop button in the wip column.

## Phase 6 — Log exporter (SQLite → filesystem)

**`ralphman/log_exporter.py`**: a sync thread that, per goal DB, appends
events past the `exported` high-water mark into `.ralph/<run-id>/iter-NN.jsonl`
(plus `config.json` and system prompts, matching today's format). Idempotent
and restart-safe via the high-water mark. Filesystem archive with real file
dates; SQLite remains authoritative.

## Phase 7 — Logs view polish

Port the chat's visual language into the existing filesystem-based Logs view:
collapsible tool bubbles, better event-kind styling, the filter box kept. File
dates stay as-is. Purely a frontend change.

## Phase 8 — Tests & docs

- Migration step-up tests for both new schemas; board store tests; scheduler
  lifecycle tests (complete/failed/stop/recovery) with a fake loop engine;
  exporter idempotency tests; JS behavior tests via the existing harness.
- README updates: new views, new endpoints, the "SQLite is source of truth"
  rule, and a note that `ralph/` + feeder are the frozen disaster-recovery path.

## Phase 8b — Git worktree execution

Each loop runs in its own Git worktree on its own branch
(`ralph/<card-id>`), created from the main checkout. On `complete` the
scheduler auto-merges the branch into master (the loop's own test runs
are the gate; review is a future goal) and removes the worktree. On
`failed`/`stopped` the branch is kept for inspection and the worktree is
removed. Recovery prunes stale worktrees. See
`goals/08-git-worktrees.md`.

## Phase 9 — Cleanup refactor (post-milestone)

Move the migration modules (`migrations.py`, `chat_migrations.py`,
`board_migrations.py`) out of the `ralphman/` root into a
`ralphman/migrations/` package. Pure refactor, no behaviour changes;
runs after everything else is green. See
`goals/09-migrations-folder-refactor.md`.

## Build order

Phases 1 → 2 → 3 → 4 → 5 are strictly sequential; 6 and 7 are independent of
each other and can happen anytime after 2. Milestone one is phases 1–5 (board
+ scheduler + UI working end-to-end); 6–7 are polish; 8 (worktree execution) follows; 9 (migrations folder
refactor) runs last, after everything else is green.

## Design notes

- A **failed column** (not a status flag) keeps the board honest about what
  happened without a second axis of state.
- `position` as a REAL means reordering is O(1) writes; if it ever gets sparse
  enough to matter, a rebuild migration fixes it.

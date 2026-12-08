# Goal 08: Execute loops in Git worktrees (branch per card, merge on success)

## Context

We are building a SQLite-backed Kanban board + in-server scheduler. The
master plan is in `investigations/kanban-scheduler-plan.md` (read it first).
Goals 01–07 are done (storage, engine, scheduler, API/SSE, UI, log
exporter). This goal changes where loops execute: each loop runs in its
own Git worktree on its own branch, instead of in the main checkout.

Decisions already made (do not relitigate):
- On loop **complete**: the loop is good at running tests, so the branch is
  auto-merged back into master by the scheduler, then the worktree is
  removed. A review step is planned for later but is explicitly out of
  scope here.
- On loop **failed** or **stopped**: the branch is kept for inspection;
  the worktree is removed (branch-only retention saves disk).
- Review functionality is a future goal — do not build it.

## Hard constraints

- Do NOT modify `ralph_feeder.py`, the `goals/` folder contents, or the
  `ralph/` package.
- The RalphMan server and feeder keep running from the main checkout;
  only loop execution moves to worktrees.
- Dependency-free: Python stdlib only. Git is invoked via subprocess
  (the same `tools/run_command` shell detection is fine to reuse).
- All schema changes go through `ralphman/migrations.py` as a new
  append-only migration — never edit shipped migrations.
- Tests must not touch the real repository's branches or worktrees; use
  temporary git repos created in temp dirs.

## What to build

### 1. Migration: `branch` column on cards

Append a migration to the board schema adding `branch` TEXT (nullable) to
`cards`. Default naming scheme: `ralph/<card-id>`. Step-up test included.

### 2. Worktree manager (`ralphman/worktrees.py`)

A small module owning all git worktree operations:
- `create(card_id, branch, base="master")` — `git worktree add <path> -b
  <branch>` from the main checkout. Worktree paths live under a
  configurable root (default: `<repo>/.worktrees/<card-id>`); add
  `.worktrees/` to `.gitignore`.
- `remove(card_id)` — `git worktree remove --force <path>` (the loop may
  have left untracked files).
- `merge(card_id, branch)` — merge the branch into master. Use a merge
  commit (`--no-ff`) so loop work is a visible unit in history. If the
  merge conflicts, abort it (`git merge --abort`) and report failure —
  never leave the main checkout in a conflicted state.
- `prune()` — `git worktree prune` plus removal of stale worktree
  directories for cards that no longer exist or are not in wip.
- All operations return structured results (ok/error message); the
  scheduler decides policy, this module just executes.

### 3. Scheduler changes (`ralphman/scheduler.py`)

- On pickup: create the branch + worktree, record `branch` on the card,
  pass the worktree path as the engine's workspace.
- On `complete`: merge into master per the policy above; on successful
  merge remove the worktree and move the card to done. On merge failure
  (conflict), move the card to **failed** with the conflict recorded in
  `error` and keep the branch.
- On `failed`/`stopped`: remove the worktree, keep the branch, move the
  card to failed as before.
- On `recover()` (server startup): move stale wip cards to failed as
  before, and prune their worktrees.
- The engine itself (`ralph2/`) must not change — it already takes a
  workspace parameter. If something forces an engine change, stop and
  note it in PROGRESS.md instead.

### 4. UI (small)

- Show the branch name on wip/done/failed cards in the Board view.
- Nothing else changes; no diff viewer (future work).

### 5. Tests

- `ralphman/tests/test_worktrees.py` against temporary git repos:
  create/remove/merge happy paths; conflict detection aborts cleanly and
  leaves master untouched; prune removes stale worktrees.
- Scheduler tests extended (fake engine): complete → merged + worktree
  removed + done; merge conflict → failed with error, branch kept;
  failed/stopped → worktree removed, branch kept; recover() prunes.
- Migration step-up test for the `branch` column.

## Definition of done

- [ ] New tests pass; all existing suites pass (no regressions).
- [ ] Manual smoke test: run a card end-to-end in a scratch repo — loop
      executes in a worktree, commits land on its branch, merge puts them
      on master, worktree is gone, card is done.
- [ ] `.worktrees/` is gitignored; main checkout is never left in a
      conflicted or dirty state by the scheduler.
- [ ] `ralph/`, `ralph_feeder.py`, and other goal files untouched.
- [ ] Update `PROGRESS.md`.

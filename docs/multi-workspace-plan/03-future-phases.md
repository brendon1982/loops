# Future phases and open items

## Phase 5 — Feature worktrees (NEXT — parked on the board)

Kick-off procedure and goal list are in `00-status.md`. The board holds
the feature as a draft with 5 chained goals: (1) features migration
`worktree_path`/`branch`/`base_sha`; (2) git-worktree helper module
(fixture-repo tests, explicit-path removal — `git worktree prune`
cannot be trusted); (3) coordinator lifecycle hooks + loop-runner
workspace resolution; (4) scanner exclusions + prompt update; (5)
end-to-end validation.

Spec detail:

- Migration adds `worktree_path` / `branch` / `base_sha` to features
  (step-up tested — fresh-DB tests pass silently without the
  registration on an upgrade path).
- Coordinator lifecycle hooks: create the worktree when the feature's
  first goal enters wip; cleanup is explicit only, never automatic on
  feature-complete (decision 3 — the merge agent may not have run).
- Loop runner resolves the workspace directory from the card's feature
  instead of `paths.ROOT_DIR`.
- Scanner exclusions (file-size guardrail walker, dup-lint, semgrep
  roots, ruff) driven by the configured `worktree_root`.
- Prompt update: "you are on a feature branch in a worktree — commit
  locally, never merge or push." Old prompt default goes through the
  stale-refresh list so existing boards converge.

**Dist/source seam (critical for the worktree goals).** The server runs from the
`dist/` artifact while live data lives under the source checkout (the
bridge launcher). Without the `--root` stopgap, `paths.ROOT_DIR`
resolves to the *dist* folder, so a loop would edit the throwaway build
copy. Requirements:

- The **worktree base is always the source checkout**, never the dist
  artifact.
- The loop-runner resolution must establish "the real source checkout"
  as the base directory, not blindly trust `paths.ROOT_DIR`. The
  interim stopgap is that the bridge launcher passes
  `--root <source checkout>` (commit 992f554); Phase 5 supersedes it
  by making the base explicit in the worktree/feature model.

Phase 5 does not strictly depend on the data-hierarchy work — the
absolute-board-path invariant (decision 6) already holds. It runs
against the current single-workspace setup and gets parameterized by
registry entry later.

## Phase 6 — Chat scope swap

`set_workspace_scope(path)` tool: mutates the chat's scoped root
(stored on the chat row, re-read each turn — same freshness pattern as
the guidance section), moving `run_command` cwd and file-tool roots
with it. Board/goal tools stay server-scoped regardless of the chat's
file scope. Deliberately decoupled from any merge-chat design: it is a
general capability, and "discover the card's worktree, hop in, hop
out" is its hardest future user, not its definition. No sandboxing is
attempted (decision 8).

## Phase 7 — UI scoping

Largely falls out of server-per-workspace: each server serves its own
full UI; the control plane's switcher is the only cross-workspace
surface.

## Superseded: old Phase 3 (data hierarchy) and Phase 4 (move script)

The distribution model absorbed both: `dist/` carries its own data via
manual copy, and the shared source data folder means there is no
physical relocation of a live checkout's data to script. Retained
concepts for a later "full distribution" phase:

- Persisted paths become workspace-relative (notably `cards.goal_db`);
  `.ralph`/log/lock paths derive from the data location (decision 10).
- Any migration is built and tested against a snapshot of the live
  board.db, not a fresh dir — fresh DBs run migrations from 0 and pass
  silently (the trap AGENTS.md calls out).

## Open items / future exploration

- **Merge-chat ergonomics**: trial the existing chat agent with the
  scope-swap tool before designing merge triggers (ask-agent option vs.
  an owning chat that creates goals, watches, reviews, then merges).
  May add a goal; should not change the architecture.
- **Merge-agent access pattern**: the merge happens in the main
  checkout (`git merge` runs there); the agent needs both directories
  in one session. The scope swap moves cwd naturally; no sandboxing.
- **Drift on main**: work committed directly to main while feature
  branches are in flight makes merges harder. Accepted for now; the
  platform's own rules already discourage committing to main outside
  loops.

## Manual steps / recovery

Most phases are fully automated by the loop. Manual user actions are
called out here so the recovery path is written down *before* the
action, not after.

- **Building/launching the distribution** (current operating model,
  see `00-status.md`): `build_dist.cmd` rebuilds; the data folder is
  copied manually if needed; `ralphman-shared-data.cmd` launches.
  **Recovery**: if the dist launch ever breaks, run the server from the
  source checkout — the disaster-recovery fallback. Source is never
  blocked by a broken dist. An off-machine backup of the data folder
  exists for data disaster recovery.
- **Kicking off Phase 5**: flip the feature to running and move all 5
  goals to todo at once (see `00-status.md`). No server shutdown
  needed; the Phase 5 validation uses scratch ports and never touches the
  live server's data dir.

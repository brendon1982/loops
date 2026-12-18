# Multi-workspace plan — index

Working plan for turning RalphMan from a single-workspace loop platform
into a platform that hosts N arbitrary code bases ("workspaces"), with
each feature running in its own Git worktree. These docs are the durable
record of the design decisions; the chats that produced them are
ephemeral. Companion docs: `workspace-isolation.md` (console/process
isolation for many concurrent instances), `data-dir-ownership.md` (one
writer per data dir).

## Reading order

| Doc | Contents | Read when |
|---|---|---|
| `00-status.md` | Current state: what's done, what's next, verified setup, operational gotchas | **Always first.** Start here. |
| `01-decisions.md` | Settled vocabulary + the 10 design decisions | Before proposing changes to the design — decisions are settled; don't relitigate them. |
| `02-history.md` | Phase 0/1/2/3-pre detail: exercises, findings, validation records | Only for historical context — these phases are DONE. |
| `03-future-phases.md` | Phase 5 (feature worktrees) spec, Phase 6, 7, superseded 3/4, open items, manual steps | When working on Phase 5 or planning what comes after. |

## Summary of where things stand

- **Done**: Phase 0 (dev worktree exercise), Phase 1 (terminology
  pass), Phase 2 (control plane + registry), Phase 3-pre (distribution
  seed — launch from `dist/`).
- **In progress / next**: Phase 5 (feature worktrees) — parked on the
  board as a draft feature with 5 chained goals; kick it off per
  `00-status.md`.
- **Later**: Phase 6 (chat scope swap), merge-chat exploration
  (user-driven), Phase 7 (UI scoping). Old Phases 3/4 (data hierarchy +
  move script) were superseded by the distribution model.

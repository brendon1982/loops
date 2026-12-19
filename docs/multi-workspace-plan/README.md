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
| `03-future-phases.md` | Phase 5 spec (done, design record); Phase 6, 7, superseded 3/4, open items, manual steps; the agreed post-Phase-6 follow-up plan (prompt consolidation, board-note slim, skills) | When working on Phase 6 or planning what comes after. |
| `04-validation.md` | Phase 5 end-to-end validation record (scenario, evidence, deviations) | When you need proof of the worktree lifecycle behavior. |
| `05-phase6-validation.md` | Phase 6 end-to-end validation record (scope swap behavior, evidence) | When you need proof of the scope-swap behavior. |
| `06-data-relocation.md` | Data-dir relocation procedure + `tools/relocate_data.py` (dry-run, copy-verify-remove, rollback, DR notes, validation evidence) | Before moving the data dir, or when changing anything path-derivation related. |
| `07-phase7-validation.md` | Phase 7 end-to-end validation record (control plane launch/supervision/drift/route split) | When you need proof of the control-plane behavior. |
| `08-board-instancing-validation.md` | `--instance` board-isolation validation record (instanced vs shared files, isolation evidence) | When you need proof of the instance data contract. |

## Summary of where things stand

- **Done**: Phase 0 (dev worktree exercise), Phase 1 (terminology
  pass), Phase 2 (control plane + registry), Phase 3-pre (distribution
  seed — launch from `dist/`), Phase 5 (feature worktrees — validated
  end to end; record in `04-validation.md`), Phase 6 (chat scope
  swap — validated; record in `05-phase6-validation.md`), the
  data-location independence work (persisted/derived paths no longer
  assume the data dir lives in the source tree), **Phase 7
  (control-plane extraction — validated; record in
  `07-phase7-validation.md`)**, board instancing (record in
  `08-board-instancing-validation.md`), and **the live data-dir
  relocation** (manual step completed; procedure in
  `06-data-relocation.md`). The live operating model is now: a
  separate control-plane process registers workspaces and launches
  workspace servers from the switcher; the data dir lives outside the
  source tree; the bridge launcher has been removed.
- **Next**: Phase 8 (UI scoping — depends on Phase 7, which has
  landed). After that, the agreed follow-up sequence (detail in
  `03-future-phases.md`, deprioritized to the end per user decision):
  prompt-consolidation cleanup (loop-prompt collapse + pipeline-tables
  drop), slim the board guidance note to mechanics, then the skills
  mechanism (board-authoring + goal-drafting as first tenants). Then
  merge-chat exploration (user-driven). Old
  Phases 3/4 (data hierarchy + move script) were superseded by the
  distribution model, but the move mechanics themselves are now
  delivered as tooling.

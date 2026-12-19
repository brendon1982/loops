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
| `00-status.md` | Current state: the live operating model, per-phase completion state, verified setup, operational gotchas | **Always first.** Start here. |
| `01-decisions.md` | Settled vocabulary + the 10 design decisions | Before proposing changes to the design — decisions are settled; don't relitigate them. |
| `02-history.md` | Phase 0/1/2/3-pre detail: exercises, findings, validation records | Only for historical context — these phases are DONE. |
| `03-future-phases.md` | Every phase's design record (5, 6, 7, superseded 3/4), the **standing UI scoping contract**, open items, manual steps, and the follow-up record (skills mechanism **landed**; prompt consolidation, feature-level depends_on, and skills config **scheduled as board features**; merge-chat exploration **resolved**) | When changing the control plane, a workspace server, or the shared client modules — the UI scoping contract is standing text. |
| `04-validation.md` | Phase 5 end-to-end validation record (scenario, evidence, deviations) | When you need proof of the worktree lifecycle behavior. |
| `05-phase6-validation.md` | Phase 6 end-to-end validation record (scope swap behavior, evidence) | When you need proof of the scope-swap behavior. |
| `06-data-relocation.md` | Data-dir relocation procedure + `tools/relocate_data.py` (dry-run, copy-verify-remove, rollback, DR notes, validation evidence) | Before moving the data dir, or when changing anything path-derivation related. |
| `07-phase7-validation.md` | Phase 7 end-to-end validation record (control plane launch/supervision/drift/route split) | When you need proof of the control-plane behavior. |
| `08-board-instancing-validation.md` | `--instance` board-isolation validation record (instanced vs shared files, isolation evidence) | When you need proof of the instance data contract. |
| `09-skills-validation.md` | Skills mechanism end-to-end validation record (listing gating, built-in resolution, workspace override, scope-swap immunity, traversal rejection) | When you need proof of the skills contract. |

All numbered phases are done — the plan is **closed** (see
"Plan status: closed" in `00-status.md`). What remains is the
deprioritized follow-up sequence and the parked explorations, both
detailed in `03-future-phases.md`.

## Summary of where things stand

- **Done — every numbered phase**: Phase 0 (dev worktree exercise),
  Phase 1 (terminology pass), Phase 2 (control plane + registry),
  Phase 3-pre (distribution seed — launch from `dist/`), Phase 5
  (feature worktrees; record in `04-validation.md`), Phase 6 (chat
  scope swap; record in `05-phase6-validation.md`), the data-location
  independence work (persisted/derived paths no longer assume the data
  dir lives in the source tree), Phase 7 (control-plane extraction;
  record in `07-phase7-validation.md`), board instancing (record in
  `08-board-instancing-validation.md`), **the live data-dir
  relocation** (manual step completed; procedure in
  `06-data-relocation.md`), and **Phase 8** (UI scoping — audited
  against the delivered code, no gaps, contract codified as standing
  text). Old Phases 3/4 (data hierarchy + move script) were
  superseded by the distribution model, but the move mechanics
  themselves are delivered as tooling.
- **Live operating model**: a separate control-plane process holds the
  registry and launches workspace servers as supervised siblings from
  the switcher; the data dir lives outside the source tree and its
  files carry the default **unsuffixed** names (the derived launch
  command deliberately omits `--instance`); cross-workspace navigation
  is a plain browser navigation to each server's own port. The
  source-tree launchers and the bridge launcher are gone — the control
  plane is the launch path, with `python server.py` from the source
  checkout as the disaster-recovery fallback.
- **Open / parked** (nothing here is a numbered phase):
  - **UI scoping is a standing contract**, not a completed task — any
    change to the control plane, a workspace server, or the shared
    client modules must keep it true (four points + pinned tests in
    `03-future-phases.md`).
  - The **follow-up sequence**: the board-note slim and the skills
    mechanism **landed** (skills went in directly — no intermediary
    stopgap, per user decision; record in `09-skills-validation.md`).
    Feature-level `depends_on` with shared worktrees has **landed**
    (see `03-future-phases.md`). Skills enable/disable
    configuration has **landed and been validated** on a scratch
    instance (settings API + toggles; evidence appended to
    `09-skills-validation.md`). The remaining follow-up is
    **scheduled as a board feature** (2026-12-19): prompt
    consolidation (loop-prompt collapse + pipeline-tables drop).
  - **Per-run run identity** in goal events **landed** (was a draft
    card): a per-run `run_id` on events + iterations, generated in the
    loop engine and persisted by the sink, with a historical backfill
    (iterations table documented lossy for past runs), UI iteration-rail
    grouping by `(run_id, iteration)`, and run_id-suffixed `.ralph`
    export folders — so retries no longer overwrite prior runs. Not part
    of the numbered plan. (Commit `229cb81`.)
  - **Merge-chat ergonomics — resolved** (2026-12-19): the user
    trialed the chat-driven merge flow directly (scope-swap into the
    worktree, review and merge through chat) and is satisfied with it;
    no merge-trigger design or architecture change needed.
  - Feature-level `depends_on` with a shared worktree — **landed**
    (2026-12-19; was recorded as an idea only, then scheduled and
    shipped as a board feature — see `03-future-phases.md`).

# Future phases and open items

## Phase 5 — Feature worktrees (DONE — 2026-12-18)

Landed as five chained goals on the board (commits `1e348b0`,
`acd9b79`, `65fc71e`, `56ce330`, `a302400`); the end-to-end
validation record is `04-validation.md`. The spec below is kept as
the design record.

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

**Dist/source seam (critical for the worktree goals).** Historically,
the server ran from the `dist/` artifact while live data lived under
the source checkout (via the bridge launcher, since removed). Without
the `--root` stopgap, `paths.ROOT_DIR` resolves to the *dist* folder,
so a loop would edit the throwaway build copy. Requirements:

- The **worktree base is always the source checkout**, never the dist
  artifact.
- The loop-runner resolution must establish "the real source checkout"
  as the base directory, not blindly trust `paths.ROOT_DIR`. The
  interim stopgap was that the bridge launcher passed
  `--root <source checkout>` (commit 992f554); Phase 5 supersedes it
  by making the base explicit in the worktree/feature model. The live
  data dir has since been relocated outside the source tree entirely
  (`06-data-relocation.md`), so the dist/source seam no longer applies
to the current setup — the invariant (worktree base = source
  checkout) is what survives.

Phase 5 did not strictly depend on the data-hierarchy work — the
absolute-board-path invariant (decision 6) already held. It ran
against the current single-workspace setup and gets parameterized by
registry entry later.

## Phase 2 follow-up — registry describes the final layout (DONE)

Each registry entry now fully declares the target layout: workspace
directory (the source checkout), data location (the relocated data
dir), optional dist location, and optional launch command. The launch
manager runs the declared command verbatim when set, else derives the
`--root`/`--data-dir` form (the derived command is what keeps the
override switches meaningful — see the standing rules below). After
the manual relocation move, the entry's declaration is verified
against the filesystem with `tools/check_registry_drift.py` (CLI) or
the `/api/workspaces/<id>/drift` endpoints; drift means the declared
paths no longer match reality. Entries predating the new fields keep
working — the fields are optional with derived defaults, so old rows
need no migration action.

## Phase 6 — Chat scope swap (DONE 2026-12-19)

Spec retained as the design record; validation evidence in
`05-phase6-validation.md`.

`set_workspace_scope(path)` tool: mutates the chat's scoped root
(stored on the chat row, re-read each turn — same freshness pattern as
the guidance section), moving `run_command` cwd and file-tool roots
with it. Board/goal tools stay server-scoped regardless of the chat's
file scope. Deliberately decoupled from any merge-chat design: it is a
general capability, and "discover the card's worktree, hop in, hop
out" is its hardest future user, not its definition. No sandboxing is
attempted (decision 8).

## Follow-up work after Phase 6 — agreed plan (2026-12-19)

A design discussion settled the sequence for prompt-knowledge
architecture work. Three pieces. **Two have landed** (B and C, the
skills mechanism feature); **A is scheduled** — it is orthogonal to
skills and was not absorbed by that feature.

### A. Prompt consolidation cleanup (independent — SCHEDULED 2026-12-19)

Scheduled as a board feature (draft → to be started) after the
follow-up sequence was reviewed: the loop-prompt collapse and
the pipeline-tables drop are drafted as its two goals. They were
considered as an intermediary step before the skills mechanism, but
the user decision went **straight to skills** — no stopgap was built,
and nothing in this piece was absorbed by the skills feature.

- **Loop prompt collapse.** The loop prompt currently resolves
  three ways: the board DB's `loop_config` row wins, then the
  `loopPrompt` setting, then the engine default. The board-DB layer
  existed to anticipate per-workspace boards, but every workspace
  gets its own board DB *and* its own settings.json together, so the
  two layers live and die in the same folder — and they have already
  drifted (the DB copy silently shadows the settings copy, so editing
  `loopPrompt` in settings appears to do nothing).
  Decision: **promote the board DB's current winning text into
  settings.json, then drop `loop_config` entirely — one piece of
  work.** The promoted text is the DB version (preserves current
  behavior); reconcile the drift against the settings version first.
- **Pipeline tables drop.** `pipeline_steps` (and the retired
  pipeline's prompt columns) are dead weight from the removed review
  pipeline. Drop them via an append-only, step-up-tested migration —
  but first verify no live code still reads the tables, or the
  upgraded DB crashes readers.

### B. Slim the board guidance note (LANDED)

Landed as the second goal of the skills mechanism feature, right
after C's foundation. Outcome: `BOARD_GUIDANCE_NOTE`
(`ralphman/chat_engine/prompt_constants.py`) trimmed from ~2.9 KB to
the mechanics core with a closing pointer at the skills; the moved
playbooks are absorbed by the `working-with-the-board` built-in skill
(the authoritative machine-readable copy). Original analysis:

`BOARD_GUIDANCE_NOTE` conflated two jobs:

1. **Mechanics** — columns, scheduler ownership of wip/done,
   `goal_stop` as the only manual lever, watch-parks-the-turn.
   These prevent *wrong actions* and must stay **always-injected**,
   trimmed to a short core. Keeping them in the system prompt also
   largely nullifies the skill trigger-reliability failure mode:
   the agent that reads the mechanics note is primed to load the
   skills when it starts composing.
2. **Authoring playbooks** — feature composition choreography,
   depends_on chaining, goal-brief quality. These matter only when
   the model is composing cards; they are skill-shaped (long,
   conditional, per-workspace-tunable). The note's closing line
   ("write the goal body as a complete brief...") is already a
   pointer to the goal-writing recipe — the natural hook for the
   skills work.

This piece is the trim: keep the mechanics, stop riding the
playbooks every turn. (Was temporarily parked until C's foundation
landed; the trim landed immediately after it.)

### C. Skills mechanism (the real project) — LANDED 2026-12-19

**Landed** as a three-goal feature (foundation: resolver +
`read_skill` tool + level-1 listing; B's note trim; end-to-end
validation — record in `09-skills-validation.md`). The mechanism went
in **directly**: the plan originally contemplated an intermediary
stopgap before the real mechanism, but the user decision was to go
straight to skills, so no stopgap exists and none was built. What
landed matches the agreed properties below, with one deviation kept
open (the skills home — see the follow-up bullet). Original spec:

A progressive-disclosure mechanism for procedural knowledge, after
the harness-skills concept (name + description always in context;
body read on demand; resources deeper). Agreed properties:

- **Skills live in the workspace's data location** — per-workspace by
  construction, reachable regardless of the chat's file scope. This
  is why C must wait for Phase 6: before the scope swap, the right
  home for skills was a guess; after it, the answer is obvious (the
  server resolves them; the model reads them through whatever scope
  is active).
- **Level-1 listing is injected by the server**, presence-gated (the
  existing `has_board_tool` append pattern), so it costs two lines
  per skill instead of the full recipe.
- **First tenants**: a board-authoring skill (goal drafting as a
  section or sibling — they are used together) and the merge-chat /
  validation recipes that are currently re-derived in chats.
- **Follow-up (open)**: the built-in playbooks live in
  `ralphman/skills/` today because the workspace data location did
  not exist as a skills home before Phase 6's scope swap. Per the
  convention above, the resolver's workspace root (`.skills/`,
  override semantics) should become the real home once it is a known
  quantity — i.e. when the control plane / data-dir work defines it.
  Until then a workspace can already override a built-in by shipping
  the same name under its workspace skills root (override semantics).
  This is the one agreed property the landing deliberately left open.
- **Trigger reliability caveat**: the model decides when to load a
  skill; descriptions must state when to load ("load before
  composing any goal card"). This is acceptable for playbooks and
  unacceptable for mechanics — hence B's split.

### Why this order

- **A** has no dependencies on Phase 6 and no design surface; it can
  land any time after the current work, in parallel if desired.
  (Scheduled as a board feature on 2026-12-19; first in the
  follow-up sequence.)
- **B** is cheap and immediately valuable, but its parked content
  needs somewhere to live until C exists — do it after Phase 6.
  (Landed: the trim rode on the skills feature, right after C's
  foundation.)
- **C** is a new mechanism with real design surface (trigger
  reliability, data-dir convention, registry interaction); building
  it before Phase 6 risks picking a skills home the scope swap then
  has to re-think. Do not merge B and C into one feature: the trim
  must not be blocked on proving the mechanism. (Landed as designed.)

### Knowledge-layer end state

- **settings.json** — short per-workspace knobs (promoted loop
  prompt, limits, paths).
- **Skills (data dir)** — longer procedural knowledge, per
  workspace, overridable per workspace (a workspace may want a
  different goal formula; RalphMan is a generic loop runner).
- **`promptFiles` / AGENTS.md** — code conventions, workspace-relative,
  unchanged.

## Standing rules for future features

- **Docs stay current in the same landing.** Every feature that lands
  updates `docs/multi-workspace-plan/` (status, phase state, affected
  specs) in its own feature-branch commit — doc updates are part of
  the goal's completion proof, never deferred to a later cleanup.
  (User decision, 2026-12-19.)
- **Override switches stay.** `--root` / `RALPH_SOURCE_ROOT` remain
  indefinitely (they become redundant only when the control plane is
  fully done, far future). `--root` is the workspace-directory
  designation; the env-wins-else-flag resolution is kept as-is.
- **Reconcile-before-merge is the default git workflow.** Every
  feature merge follows the same sequence: merge `master` INTO the
  feature worktree, run the full test suite against the reconciled
  state, and only then merge the feature branch INTO `master`. Master
  only ever receives merges that are known-good. This is what keeps
  parallel features from colliding: independent features can run
  simultaneously and each reconciles before merging out. (User
  decision, 2026-12-19.) Two further steps belong to the same sequence:
  a **trunk-identity check** immediately before merging into `master`
  (the trunk must still point at the commit the reconciled suite ran
  against — record it and compare with `git rev-parse`; if it moved,
  re-reconcile, re-run the suite, and re-verify), and **post-merge fast
  gates on `master`** (ruff, semgrep, file-size guardrail — seconds,
  not minutes) after every merge, with a failure treated as an
  immediate follow-up fix rather than a silently broken `master`.
- **Cross-feature code dependencies are gated by feature-level links;
  the manual gate is the fallback for unlinked features.** A
  feature-level `depends_on` link makes the scheduler hold back the
  dependent feature's goals until the predecessor feature completes,
  and the linked group shares one worktree/branch that merges once —
  so there is no stale-base problem between linked features. This
  matters because a goal being *done* means committed on its feature
  branch — **not** merged to `master`. When features are left
  unlinked, the manual practice still applies: hold the dependent
  feature in draft / its goals in backlog until the predecessor's
  branch is merged into `master`, or its worktree will be cut from
  stale master.

## Feature-level depends_on with shared worktrees (LANDED 2026-12-19)

**Landed** as a three-goal board feature (schema + link operations,
scheduler/coordinator gating + shared worktree, and the
prompt/skill/tool-spec updates). Originally recorded as an idea only
(user decision, 2026-12-19); it replaces the manual cross-feature gate
(described in the standing rules above) as the platform mechanism:

- **Feature links**: a `feature_links` table (catalogue `board.db`)
  keyed on feature ids — the feature-level counterpart of `card_links`,
  kept separate because the two id namespaces are disjoint. Same
  relation kinds (`depends_on` / `related_to`), same rules
  (no self-links, cycle detection for `depends_on` — the sole
  sequencing edge).
- **Scheduler gating**: the scheduler flags each todo card whose
  predecessor feature is not `complete`, and the coordinator's
  eligibility hook refuses it — a dependent feature's goals are held
  back until the predecessor feature completes (a feature completes on
  its own once all its goals are done).
- **Shared worktree**: a linked feature whose predecessor already has
  a worktree adopts its `worktree_path`/`branch`/`base_sha` triple
  instead of creating its own, so the whole linked group commits to
  one branch and the chain merges once — no stale-base problem
  between linked features. Worktree removal stays explicit-only and
  is refused while an unfinished feature still references the shared
  worktree.
- **Tool surface**: a `feature_link` chat tool (add/remove/list)
  mirrors `goal_link`; the board mechanics note and the
  `working-with-the-board` skill describe the gating and shared-
  worktree semantics.

## Phase 7 — Control-plane extraction (done)

**Done.** The control plane exists as its own entry point,
`ralphman/control_plane.py` (a standalone module rather than a flag on
`server.py` — the server's import graph pulls the board/chat/scheduler
stack, which the control plane must never import):

```
python control_plane.py [--port 8100] [--data-dir DIR]
```

- Serves only the registry API (`/api/workspaces` CRUD + drift +
  instance supervision `/start|stop|status`), the cross-origin
  workspace-page back-channel (`/api/workspaces/<id>/peers` plus the
  peers SSE stream `/api/workspaces/<id>/events` — full peers
  snapshots on connect and on every registry/supervision change), the
  aggregated instance status (`/api/workspaces-status`), and a minimal
  UI shell hosting the switcher view. Board/chat/logs/workspace
  events/health/settings paths are 404 by construction.
- The registry DB and launcher logs live in the control plane's own
  data dir (`--data-dir` relocates both, like any server's) — never
  inside a workspace's data location.
- Holds the LaunchManager unchanged: one detached `server.py` per
  registry entry, launched as siblings. Shutdown asks launched
  instances to stop (courtesy — they are detached) before releasing
  the data-dir lock.
- The extraction moved no responsibility — only *where the registry
  and launch machinery live* (decision 1 keeps all board/chat/
  coordinator/scheduler machinery per-server).

The switcher extraction completed the split: workspace servers no
longer route any `/api/workspaces*` path (every registry verb 404s
there), and the control plane UI navigates to a running workspace's
UI on its port instead of proxying it — the workspace UI ships no
switcher view. The control plane is now the single cross-workspace
navigation surface.

Sequencing honored: this landed **before** the data-directory
relocation manual step, so the relocated workspace can be registered
into a real, separate control plane.

## --instance board isolation (DONE 2026-12-19)

The `--instance` flag now carries the complete per-server data
contract, validated end to end on a scratch instance (record:
`08-board-instancing-validation.md`):

- **Instanced** (suffixed `board-<instance>.db`, `chats-<instance>.db`,
  `settings-<instance>.json`, `server-<instance>.log`): the board
  catalogue, the chat catalogue, settings, and the server log. Two
  servers with different instance names sharing one data dir see
  disjoint boards — verified by creating a card on one instance and
  confirming a no-instance server on the same data dir cannot see it.
- **Shared by design** (unsuffixed): goal databases
  (`goals/goal-<card_id>.db`) — card ids are globally unique, so
  per-card goal files cannot collide across instances. Also shared:
  the `server.lock`/`server.pid` data-dir lock (one server per data
  dir regardless of instance name) and the `.ralph/` export tree.
- The default (no-instance) server keeps the unsuffixed names —
  `board.db`, `chats.db`, `settings.json`, `server.log` — so the live
  setup is unaffected (purely additive, no migration).

This closes the earlier gap where `--instance` suffixed only the
chat/settings/log files while the board catalogue stayed shared — a
second instance silently saw (and could mutate) the first instance's
board. The instance name is also the identity recorded on cards
(`cards.instance`), so a board row can always be traced to the
instance that created it.

## Phase 8 — UI scoping (done)

Largely fell out of server-per-workspace: each server serves its own
full UI; the control plane's switcher is the only cross-workspace
surface. The audit found no gaps — the delivered code already
satisfied the whole contract — so Phase 8 landed as the codification
below plus test pins, with no behavior change.

### UI scoping contract (standing)

This is the standing contract, not an aspiration. Any change to the
control plane, a workspace server, or the shared client modules must
keep it true; the pinned tests are cited per point.

1. **Each workspace server serves its own full UI on its own port** —
   board, chat, events, logs, health, settings: everything.
2. **The control plane process serves ONLY the switcher view
   (`workspaces.js`) plus its registry/status APIs.** It serves no
   board/chat endpoints: `ControlPlaneHandler`'s verb methods dispatch
   only the registry routes, the aggregated status, the shell, and
   static files, so workspace-surface paths are 404 by construction;
   conversely a workspace server routes no `/api/workspaces*` path
   (every registry verb 404s there). Pinned by
   `test_control_plane.py` (registry-only surface, 404s on both sides)
   and `workspaces.test.js` (the control plane page registers only the
   switcher view and loads none of the workspace-server modules).
3. **Navigation between workspaces is a full browser navigation** to
   the workspace server's own URL on its port: the switcher's
   `navigateTo` seam (`workspaces.js` `workspaceServerUrl`) builds
   `http://<host>:<port>` from the status payload. There is
   deliberately **no reverse proxy and no cross-origin UI embedding** —
   the user explicitly rejected that design as overcomplicated
   (Phase 7). Pinned by `workspaces.test.js` (open button and running
   row navigate to the instance's port).
4. **Each workspace UI identifies itself via the instance indicator**
   (`instance-indicator.js`): workspace directory + instance name in
   the header, tooltip with both directories and the bound port. The
   indicator lives only on the workspace servers' pages — the control
   plane shell loads neither the module nor its element.

## Superseded: old Phase 3 (data hierarchy) and Phase 4 (move script)

The distribution model absorbed both: `dist/` carries its own data via
manual copy, and the shared source data folder means there is no
physical relocation of a live checkout's data to script. **Update
(2026-12-19): the move mechanics have since been delivered as
tooling** — `tools/relocate_data.py` with the documented procedure in
`06-data-relocation.md` (validated on copies; the live move is a
manual user step). The supersession below stands for the original
phases' design goals, but the "no script needed" rationale no longer
holds. Retained concepts for a later "full distribution" phase:

- Persisted paths become workspace-relative. `cards.goal_db` is
  already relocation-resilient via resolve-at-read: the stored column
  is a hint, and the canonical path is derived from the card id under
  the current data dir (see `01-decisions.md`). The `.ralph` export
  tree and the log/lock paths now derive from the data location
  (decision 10; classification table in `docs/paths-derivation.md`).
  `features.worktree_path` follows the same resolve-at-read pattern:
  a stored path whose directory no longer exists is re-derived from
  the feature id under the CURRENT worktree root (read-side only; the
  loop runner's workspace resolution), falling back to the source
  checkout when no canonical location exists. `chats.scoped_root`
  cannot be re-derived (the scope is user-supplied), so a stale or
  moved scope degrades to the server default per turn, logged at
  debug — settled as silent-by-design rather than surfaced to the
  chat (see `ralphman/chat_engine/turn.py`).
- Any migration is built and tested against a snapshot of the live
  board.db, not a fresh dir — fresh DBs run migrations from 0 and pass
  silently (the trap AGENTS.md calls out).

## Open items / future exploration

- **Merge-chat ergonomics — RESOLVED (2026-12-19)**: the user trialed
  the chat-driven flow directly (scope-swap into the worktree, review
  and merge through chat) and is satisfied with it — no merge-trigger
  design, no owning-chat mechanism, no architecture change needed.
  The exploration is closed; the chat-driven path is the working
  practice.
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
  see `00-status.md`): `build_dist.cmd` rebuilds (stop any server
  first — its venv holds files open); the data dir is independent of
  the source tree, so no manual copy is needed. Launch is via the
  control plane (`ralphman/control_plane.py`, own `--data-dir`), which
  registers workspaces and starts workspace servers from the switcher.
  The bridge launcher `ralphman-shared-data.cmd` was removed once the
  relocation landed. **Recovery**: if the control-plane launch ever
  breaks, run the server from the source checkout directly
  (`--root <source> --data-dir <relocated data>`) — the
  disaster-recovery fallback. Source is never blocked by a broken dist
  or control plane. An off-machine backup of the data folder exists for
  data disaster recovery.
- **After relocating the live data dir** (manual step, `06-data-relocation.md`
  — completed 2026-12-19): update the registry entry's data location
  in the switcher, then run `python tools/check_registry_drift.py` —
  exit 0 confirms the entry's declared layout (workspace directory,
  data location, dist location) matches the filesystem. A non-zero exit
  lists exactly which declared path drifted.
- **Phase 5 is complete**; its validation ran on a scratch instance
  (scratch port, scratch data dir, scratch fixture repo) and never
  touched the live server's data dir. The scratch-port discipline is
  the pattern for any future phase validation.

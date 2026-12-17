# Multi-workspace plan — workspaces, worktrees, and the control plane

Working plan for turning RalphMan from a single-workspace loop platform
into a platform that hosts N arbitrary code bases ("workspaces"), with
each feature running in its own Git worktree. This doc is the durable
record of the design decisions; the chat that produced it is ephemeral.
Companion docs: `workspace-isolation.md` (console/process isolation for
many concurrent instances), `data-dir-ownership.md` (one writer per data
dir).

## Vision

RalphMan is a self-improving coding platform, not a coding platform for
itself. Users add **workspaces** — entirely different code bases — each
with its own board, chats, goal databases, and settings. Inside a
workspace, each **feature** runs on its own Git worktree when worktrees
are enabled. The stepping stone toward parallel feature execution is
isolation: one workspace per server process, one worktree per feature.

## Vocabulary (settled)

| Term | Meaning |
|---|---|
| **Workspace** | The user-facing unit: one board, one set of chats, one server instance, one code directory. This is the word on the UI. |
| **Workspace directory** (or "workspace root") | The source-code directory a server instance runs against. |
| **Control plane** | The thin central server: workspace registry + switcher UI + (eventually) instance supervision. |
| **Registry entry** | The control-plane-side record describing a workspace: name, workspace directory, data location, optional worktree root, port. |
| **Data location / data dir** | Where a workspace's board.db, chats, goal DBs, settings, and logs live. Strictly distinct from the workspace directory on the filesystem. |

Prose discipline going forward: code and comments say *workspace
directory* for the directory and *registry entry* for the config;
"workspace" unqualified appears only in user-facing strings. (Current
code violates this — `paths.ROOT_DIR` and ~137 files use "workspace" to
mean "the RalphMan checkout". The terminology pass fixes prose, not a
code sweep: `ROOT_DIR` itself touches only 11 files.)

## Settled decisions

1. **Topology: one server process per workspace**, plus a control plane
   holding the registry and the switcher UI. All board/chat/coordinator/
   scheduler machinery stays per-server. The existing code already
   assumes one workspace per process (`paths.configure()`,
   `--data-dir`, `--instance`, `data_dir_lock`), so this is a relabeling
   of the current setup plus a registry, not a rewrite.
2. **Worktree location is a per-workspace setting** (`worktree_root`),
   suggested default `<data_dir>/worktrees/`, user-overridable. No
   `worktree_root` configured = no worktree feature for that workspace;
   work happens directly in the workspace directory. Git is required
   only when worktrees are wanted.
3. **Worktree lifecycle is feature-scoped**: `worktree_path`, `branch`,
   `base_sha` on the feature row. Created when the feature's first goal
   starts. Branches accumulate until merged. **Cleanup is explicit —
   never automatic on feature-complete** (the merge agent may not have
   run yet). Because `worktree_root` is user-chosen, worktrees are not
   guaranteed to be gitignored, so the helper must record paths itself
   and remove by explicit path; `git worktree prune` cannot be trusted.
4. **Merge is agent-driven.** No deterministic merge code, no new merge
   primitives: an agent (chat, or an ask-agent invocation) does the
   merge, review, and follow-up goals. The worktree module owns the
   branch lifecycle only, never the merge. The chat-driven merge flow
   is deliberately deferred to hands-on exploration before any merge-
   specific design is committed.
5. **Halt rule is per workspace** (falls out of server-per-workspace).
6. **Invariant: loop board tools always use the server-supplied absolute
   board path**, never anything resolved relative to the workspace
   directory. A worktree of another project never contains
   `ralphman/data/`, so relative resolution fails loudly — but the
   invariant gets stated in tool docs anyway.
7. **Migration is a standalone idempotent script** (stop server → move
   data dir → repoint). Runs once on the dev machine; kept and pruned
   later. The control plane may invoke it eventually but never owns the
   logic.
8. **No scope sandboxing.** The chat scope-swap tool sets cwd/scope; it
   does not confine `run_command`. The agent is trusted with git as it
   is today.
9. **Naming: "control plane".** Dogfooding tension accepted: platform
   features land for other workspaces before the platform itself uses
   them.

## Current-state facts that shaped the plan

- Loops run **in-process** on the scheduler's worker thread;
  `loop_runner._run_card_loop` hardcodes `workspace=paths.ROOT_DIR`.
- `paths` is process-global module state; `configure()` stops the
  scheduler/coordinator/consumers and is built for process-per-instance,
  not N live workspaces in one process.
- `cards.workspace` / `cards.instance` columns exist but are dormant.
- Stores (`BoardStore`, `ChatStore`, `SettingsStore`) are already
  path-parameterized — per-workspace data is a routing problem, not a
  store rewrite.
- `board.db` persists **absolute** `goal_db` paths per card, and
  `.ralph`/log paths derive from the workspace root. Moving the data
  dir physically would break the live board without a prior
  relative-path migration.
- The chat engine's `workspace` is already a per-turn parameter
  (`chat_api_turns.py` → `run_chat_turn`); every tool threads it. Chat
  scoping is a hardcoded-value problem, not an architectural one.
- `.gitignore` covers `ralphman/data/`, so the default worktree
  location is invisible to git status.

## Phases

### Phase 0 — Dev worktree exercise (no code changes)

`git worktree add` a platform-dev worktree; boot a second server from
it with `--data-dir` pointing at a fresh dir. The main server keeps
running on live data, untouched. Proves the two-server topology with
existing flags and surfaces the friction the control plane must solve.
(The worktree has no data dir of its own — data is gitignored — so
`--data-dir` points elsewhere.)

### Phase 1 — Terminology pass

Apply the vocabulary table across docstrings, comments, `AGENTS.md`,
and the loop prompt. Prose-level, mechanical. Lands naturally on the
Phase 0 branch.

### Phase 2 — Control plane + registry

New minimal server: registry store (name, workspace directory, data
location, `worktree_root`, port), workspace CRUD, switcher UI, and
launching workspace servers. The hub does **not** need to supervise the
main instance on day one — it manages only instances it launches.
Supervision work lands here per `workspace-isolation.md`: detached
process groups per instance, per-instance launcher logs in the
`ralphman-launch.log` format, the shared `pid_is_alive` probe as house
standard.

### Phase 3 — Data-hierarchy code changes

Persisted paths become workspace-relative (notably `cards.goal_db`);
`.ralph`/log/lock paths derive from the data location. Built and tested
on the worktree instance: main runs old absolute-path code on live
data; the worktree instance runs new code on a fresh dir **seeded with
a snapshot of the live board.db**, so the migration step-up path is
actually exercised (fresh DBs run migrations from 0 and would pass
silently — the trap `AGENTS.md` calls out).

### Phase 4 — The physical move (script)

One-off idempotent script: verify the server is stopped (lock released /
pid dead) → move the data dir → repoint → safe to re-run. Runs once on
this machine.

### Phase 5 — Feature worktrees

Migration adding `worktree_path` / `branch` / `base_sha` to features
(step-up tested). Git-worktree helper module (fixture-repo tests;
explicit-path removal). Coordinator lifecycle hooks: create on first
goal start, explicit cleanup only. Loop runner resolves the workspace
directory from the card's feature instead of `paths.ROOT_DIR`. Scanner
exclusions (file-size guardrail walker, dup-lint, semgrep roots, ruff)
driven by the configured `worktree_root`. Prompt update: "you are on a
feature branch in a worktree — commit locally, never merge or push."

Note: Phase 5 does not strictly depend on Phases 3/4 — the
absolute-board-path invariant already holds. It can run against the
current single-workspace setup and be parameterized by registry entry
later; the tradeoff is a retrofit vs. being born multi-workspace-shaped.

### Phase 6 — Chat scope swap

`set_workspace_scope(path)` tool: mutates the chat's scoped root (stored
on the chat row, re-read each turn — same freshness pattern as the
guidance section), moving `run_command` cwd and file-tool roots with
it. Board/goal tools stay server-scoped regardless of the chat's file
scope. Deliberately decoupled from any merge-chat design: it is a
general capability, and "discover the card's worktree, hop in, hop
out" is its hardest future user, not its definition.

### Phase 7 — UI scoping

Largely falls out of server-per-workspace: each server serves its own
full UI; the control plane's switcher is the only cross-workspace
surface.

## Open items / future exploration

- **Merge-chat ergonomics**: trial the existing chat agent with the
  scope-swap tool before designing merge triggers (ask-agent option vs.
  an owning chat that creates goals, watches, reviews, then merges).
  May add a goal; should not change the architecture.
- **Merge-agent access pattern**: the merge happens in the main
  checkout (`git merge` runs there); the agent needs both directories
  in one session. The scope swap moves cwd naturally; no sandboxing is
  attempted.
- **Drift on main**: work committed directly to main while feature
  branches are in flight makes merges harder. Accepted for now; the
  platform's own rules already discourage committing to main outside
  loops.

## Suggested first board slice

One goal: "Platform dev worktree + terminology pass" (Phases 0+1 — they
naturally live on the same branch). Later slices get logged as the plan
advances; not all phases become cards at once.

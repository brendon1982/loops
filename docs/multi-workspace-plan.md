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
10. **`.ralph/` run-dir moves out of the workspace directory into the
    workspace's data location** (Phase 3 scope). It currently derives
    from the code checkout (`RUNS_DIR = ROOT_DIR/.ralph`), which forces
    users to gitignore it and makes it invisible to the data hierarchy.
    The user should never see run artifacts in the source tree.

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

#### Phase 0 findings (exercised 2026-12-18)

Worktree `../ralphman-worktrees/platform` on branch `platform-dev`
(based on master) booted a second server with `--data-dir`
`C:/systems/tmp/platform-dev-data` alongside the live main-checkout
server. Verified: worktree checkout complete with `ralphman/data/`
absent; server serves its UI on a distinct port; chat/tool turns run
with cwd `C:/systems/ralphman-worktrees/platform` (confirmed via an
in-chat `pwd` probe); chat data landed only in the fresh data dir;
`data_dir_lock` did not fire; no `.ralph/` or `ralphman/data/` created
inside the worktree. The worktree server was killed after the exercise.

Friction the control plane (Phase 2) must solve:

1. **Port allocation is manual.** The default port 8000 collides with
   an already-running instance; the only guard is `--port` at launch.
   The registry should assign/own ports (or the server should fail with
   a clear "port in use" message rather than a bare bind error).
2. **Workspace root is implicit.** `paths.ROOT_DIR` derives from the
   file location of `paths.py`, so a worktree server silently scopes
   to its worktree — correct behavior, but nothing names or displays
   the workspace directory in the UI or API. Users of N instances need
   the workspace root surfaced (title, `/api/board` metadata) so they
   can tell instances apart and confirm scoping.
3. **Data dir is invisible at runtime.** The lock file is held open and
   the pid file exists, but no endpoint reports which data dir an
   instance is using. The registry should record it and the instance
   status API should echo it.
4. **Chat tool prompts do not state the workspace root.** A chat agent
   asked for its working directory answered `/workspace` (a prompt
   placeholder) until forced to run `pwd`. The loop/chat prompt should
   state the absolute workspace root, matching settled decision 6.
5. **`.ralph/` run-dir location follows the code checkout,** not the
   data dir (`RUNS_DIR = ROOT_DIR/.ralph`). Multiple instances from
   distinct worktrees are fine, but two instances sharing one checkout
   would share `.ralph/`. Worth a decision in Phase 3.
6. **Instance naming is decoupled from `--instance`.** The worktree
   server ran without `--instance` and still isolated cleanly given a
   distinct `--data-dir`; the control plane should set `--instance`
   anyway so logs/settings filenames identify the workspace.

Nothing in the existing flag surface (`--host`, `--port`, `--root`,
`--instance`, `--data-dir`) blocked the two-server topology; no
production code changes were needed.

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
standard. (The launch/supervision machinery — detached spawn,
`pid_is_alive` liveness, launcher logs, start/stop/status endpoints,
and delete-refusal while an instance runs — has landed as described.)

### Phase 3-pre — Distribution seed (launchable artifact)

Resolves the source-vs-runtime tension *before* the data-hierarchy
work. RalphMan is unique in that its source checkout is also the thing
that runs; a launchable distribution artifact separates "the code I
edit" from "the thing I launch," so source stays free for edits and the
artifact becomes the stable runtime.

Shape (Option 2 — the idiomatic Python "portable app", analogous to a
Node folder + runtime + launcher):

- **`dist/` folder (gitignored)** holds the runnable code (`ralphman/`
  source + `static/`) plus its own venv, with a data folder inside it.
  A launcher script (`.cmd`/`.bat`, matching the existing
  `ralphman.cmd` convention) activates the venv and runs the server.
- **`build_dist.py` at the repo root** produces `dist/` reproducibly:
  create/refresh it, copy the runnable code, build the venv from the
  *runtime* deps only, emit the launcher. Code-only — the data folder
  is copied in manually (single user; no build-time coupling to data
  state).
- **Dependency split** (landed): `pyproject.toml` is the source of
  truth — `[project] dependencies` holds the runtime set (tree-sitter
  + grammars; verified by importing the server chain, which pulls
  nothing else transitively) and `[project.optional-dependencies] dev`
  holds ruff, semgrep, mypy, and pytest. `requirements.txt` remains as
  a thin runtime-only compatibility shim pointing at pyproject.toml.
  Install with `pip install .` / `pip install ".[dev]"`.
- **Path-model self-containment** (landed): `paths.py` derives
  APP_DIR/STATIC_DIR/DATA_DIR/ROOT_DIR from its own `__file__`, and
  `configure()` recomputes STATIC_DIR alongside APP_DIR, so a copied
  tree resolves static/data/runs inside itself rather than borrowing
  the source checkout's layout. Verified by cold-subprocess tests over
  a synthetic tree and (when built) `dist/`. The full relative-path
  migration of persisted board paths (`cards.goal_db` etc.) is
  deferred to a later phase.
- **Dual-launch model**: launch from `dist/` (the normal path) or from
  source (the disaster-recovery fallback). A shared data folder is
  acceptable because only one instance is ever launched; a lock
  conflict errors loudly, which is the desired signal of a mistake.
- **Dual-launch validation** (landed): both paths were exercised
  end-to-end against isolated data dirs on scratch ports (every
  spawned server killed by PID afterwards; live user servers on
  :8000/:8080 untouched):
  - **`dist/` launch** — `dist/ralphman.cmd --host 127.0.0.1 --port <p>`
    started the artifact via its bundled venv, bound the port, served
    the UI (`/` 200) and all referenced static assets (`css/base.css`,
    `js/api.js`, vendored marked/purify) with 200. `/api/status`
    reported `workspace_directory` = `dist/` and `data_directory` =
    `dist/ralphman/data`, and the run wrote only inside
    `dist/ralphman/data/` (board.db, goals/, chats/, server.lock/log/pid)
    — the source checkout's `data/` was not touched. A direct
    `dist/.venv/Scripts/python.exe dist/ralphman/server.py` launch with
    an explicit `--data-dir <tmp>` behaved identically.
  - **Source launch (recovery path)** — `python ralphman/server.py
    --port <p> --data-dir <tmp>` from the source root served the UI and
    assets; `/api/status` reported the source root as workspace
    directory. It ran concurrently with a dist launch and with the live
    :8000 server without interference.
  - **Lock conflict** — a second start pointed at the same data dir
    exited immediately with RC=1 and the actionable refusal (holder
    PID, lock path, suggested `--data-dir`/`--instance`), while the
    holder kept serving. Because the source and dist default data dirs
    are distinct by construction, dual-launch cannot collide by
    default; the lock is the safety net for an explicit shared
    `--data-dir`.
  - **Source stays editable while `dist/` exists** — the build and the
    dist launch never modified the source tree (`git status` clean;
    `dist/` is gitignored); editing source requires no rebuild to
    remain a valid launch path.
  - **Manual step (user-side)**: the build is code-only by design — the
    user copies the data folder into `dist/` manually. Validation ran
    against fresh/minimal data dirs to prove launch mechanics; with the
    copied data folder the same dist launch serves the populated board.
  - Friction notes: UI assets are referenced without a `/static/`
    prefix (app convention — probe with the URL as served, not the
    directory name); `dist/.ralph` (RUNS_DIR) materializes only on
    loop runs, not on plain server boot; the dist/-local probe tests
    skip when `dist/` is absent, so re-run this manual validation after
    a rebuild.

A frozen single-executable (PyInstaller/Nuitka) is deliberately
*rejected* for the seed: the runtime deps include compiled C extensions
(tree-sitter grammars) and playwright (manages browser binaries), and
the project runs on Python 3.15 — all of which freezing tools handle
poorly. The folder+launcher form is the comfortable, reproducible
 landing; a true executable can be a later phase if ever wanted.

### Phase 3 — Data-hierarchy code changes (superseded by 3-pre for the seed)

Persisted paths become workspace-relative (notably `cards.goal_db`);
`.ralph`/log/lock paths derive from the data location. Built and tested
on the worktree instance: main runs old absolute-path code on live
data; the worktree instance runs new code on a fresh dir **seeded with
a snapshot of the live board.db**, so the migration step-up path is
actually exercised (fresh DBs run migrations from 0 and would pass
silently — the trap `AGENTS.md` calls out).

> **Status after 3-pre**: the distribution carries its own data folder,
> so there is no live-checkout data relocation to script. The relative
> path work begins incrementally inside 3-pre (self-contained launch)
> and the remaining migration is a later phase. Kept here as the
> "full distribution later" reference, not as an immediate card.

### Phase 4 — The physical move (script) (superseded by 3-pre)

One-off idempotent script: verify the server is stopped (lock released /
pid dead) → move the data dir → repoint → safe to re-run.

> **Status after 3-pre**: superseded — `dist/` brings its own data via
> manual copy, so no physical relocation of a live checkout's data is
> needed. Retained as reference only.

### Phase 5 — Feature worktrees

Migration adding `worktree_path` / `branch` / `base_sha` to features
(step-up tested). Git-worktree helper module (fixture-repo tests;
explicit-path removal). Coordinator lifecycle hooks: create on first
goal start, explicit cleanup only. Loop runner resolves the workspace
directory from the card's feature instead of `paths.ROOT_DIR`. Scanner
exclusions (file-size guardrail walker, dup-lint, semgrep roots, ruff)
driven by the configured `worktree_root`. Prompt update: "you are on a
feature branch in a worktree — commit locally, never merge or push."

**Dist/source seam (added after Phase 3-pre).** The server can now run
from the `dist/` artifact while the live data lives under the source
checkout (the bridge launcher `ralphman-shared-data.cmd`). In that
configuration `paths.ROOT_DIR` resolves to the *dist* folder (parent of
`dist/ralphman`), so a loop started from a dist-launched server would
edit the throwaway build copy. Two consequences for Phase 5:

- The **worktree base is always the source checkout**, never the dist
  artifact. Feature worktrees are created from the real repo, so the
  dist/source distinction stops mattering for loop work: a loop works
  in a worktree of source regardless of where the server was launched.
- The loop-runner resolution must therefore establish "the real source
  checkout" as the base directory, not blindly trust `paths.ROOT_DIR`
  (which is dist-relative when running from the artifact). This is the
  durable fix; the interim stopgap is that the bridge launcher passes
  `--root <source checkout>` so `ROOT_DIR` points at source even when
  the code runs from dist (commit 992f554). Phase 5 supersedes that
  stopgap by making the base explicit in the worktree/feature model.

**Current verified state (transitional setup complete).** The bridge
launcher is proven live: the server runs from `dist/` with `--root`
pointing at the source checkout and `--data-dir` at the shared source
data folder, and loops resolve the workspace to source. Two operational
notes for anyone reading cold: (1) the launcher's argument passing had a
cmd quoting bug (trailing backslash in `%~dp0` quote-escaped and glued
`--data-dir`/`--port` into `--root`) fixed in commit b233103; (2) a
dist/source launch shows **two** python `server.py` processes by design
— the launcher's wrapper process (thin parent) spawns the real listening
server as a child in its own process group. Neither is a stray. The
source checkout remains the disaster-recovery launch path.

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

## Manual steps / recovery

Most phases are fully automated by the loop. The phases that require a
manual action by the user are called out here so the recovery path is
written down *before* the action, not after.

- **Phase 3-pre (distribution seed)**: the user copies the data folder
  into `dist/` manually and runs the launcher (`dist/` launcher or
  `build_dist.py` output). **Recovery**: if the `dist/` launch ever
  breaks, the source checkout remains a working launch path — run the
  server from source (the disaster-recovery fallback). Source is never
  blocked by a broken `dist/`.

## Suggested first board slice

One goal: "Platform dev worktree + terminology pass" (Phases 0+1 — they
naturally live on the same branch). Later slices get logged as the plan
advances; not all phases become cards at once.

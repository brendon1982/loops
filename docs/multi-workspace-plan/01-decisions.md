# Settled decisions

These decisions are settled. Don't relitigate them in new work; if one
needs revisiting, update this doc deliberately rather than working
around it.

## Vocabulary

| Term | Meaning |
|---|---|
| **Workspace** | The user-facing unit: one board, one set of chats, one server instance, one code directory. This is the word on the UI. |
| **Workspace directory** (or "workspace root") | The source-code directory a server instance runs against. |
| **Control plane** | The thin central server: workspace registry + switcher UI + (eventually) instance supervision. |
| **Registry entry** | The control-plane-side record describing a workspace: name, workspace directory, data location, optional worktree root, optional dist location, optional launch command, port. It fully declares the target layout; unset optional fields fall back to derived defaults. |
| **Data location / data dir** | Where a workspace's board.db, chats, goal DBs, settings, and logs live. Strictly distinct from the workspace directory on the filesystem. |

Prose discipline: code and comments say *workspace directory* for the
directory and *registry entry* for the config; "workspace" unqualified
appears only in user-facing strings.

## The decisions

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
   `src/ralphman/data/`, so relative resolution fails loudly — but the
   invariant gets stated in tool docs anyway.
7. **Migration is a standalone idempotent script** (stop server → move
   data dir → repoint). Runs once on the dev machine; kept and pruned
   later. The control plane may invoke it eventually but never owns
   the logic. (Largely superseded by the distribution model — see
   `03-future-phases.md`.)
8. **No scope sandboxing.** The chat scope-swap tool sets cwd/scope; it
   does not confine `run_command`. The agent is trusted with git as it
   is today.
9. **Naming: "control plane".** Dogfooding tension accepted: platform
   features land for other workspaces before the platform itself uses
   them.
10. **`.ralph/` run-dir moves out of the workspace directory into the
    workspace's data location.** It used to derive from the code
    checkout (`RUNS_DIR = ROOT_DIR/.ralph`), which forced users to
    gitignore it and made it invisible to the data hierarchy. The user
    should never see run artifacts in the source tree. **Landed**: the
    run dir derives from the data location (derivation table in
    `docs/paths-derivation.md`).

## Code facts that shaped the plan (as of the design phase)

- Loops run **in-process** on the scheduler's worker thread;
  `loop_runner._run_card_loop` hardcodes `workspace=paths.ROOT_DIR`.
- `paths` is process-global module state; `configure()` stops the
  scheduler/coordinator/consumers and is built for process-per-instance,
  not N live workspaces in one process.
- `cards.workspace` / `cards.instance` columns exist but are dormant.
- Stores (`BoardStore`, `ChatStore`, `SettingsStore`) are already
  path-parameterized — per-workspace data is a routing problem, not a
  store rewrite.
- `board.db` persists **absolute** `goal_db` paths per card, but
  readers no longer depend on them: `board.resolve_goal_db` derives
  the canonical path from the card id under the current data dir and
  lets it win when the stored hint is stale (debug-log on mismatch).
  Relocating the data dir with its files therefore keeps every card's
  goal DB reachable without rewriting stored rows.
- The chat engine's `workspace` is already a per-turn parameter
  (`chat_api_turns.py` → `run_chat_turn`); every tool threads it. Chat
  scoping is a hardcoded-value problem, not an architectural one.
- `.gitignore` covers `src/ralphman/data/`, so the default worktree
  location is invisible to git status.

# Current status (updated 2026-12-19)

## Verified transitional setup (the live operating model)

- The server runs from the **`dist/` artifact** via the bridge launcher
  `ralphman-shared-data.cmd` (repo root), which passes:
  `--root <source checkout> --data-dir <source ralphman/data>`.
  Verified live via the process command line and `/api/status`
  (`workspace_directory` = source checkout).
- **Consequence**: loops resolve their workspace to the **source
  checkout** (loop_runner passes `paths.ROOT_DIR`), so loop file work
  lands in source even though the runtime code is the dist copy. The
  dist copy is a rebuildable throwaway; `build_dist.py` wipes it.
- The **source checkout remains the disaster-recovery launch path**:
  if the dist launch ever breaks, run the server from source. Source
  is never blocked by a broken dist.
- Build/launch workflow: `build_dist.cmd` (double-click wrapper around
  `build_dist.py`) → copy the data folder manually if needed →
  `ralphman-shared-data.cmd`. The data folder lives under the source
  tree, so rebuilds can never destroy it.
- A dist/source launch shows **two** python `server.py` processes by
  design: the launcher's thin wrapper parent spawns the real listening
  server as a child in its own process group. Neither is a stray.

## Phase completion state

| Phase | State |
|---|---|
| 0 — Dev worktree exercise | Done (findings in `02-history.md`) |
| 1 — Terminology pass | Done |
| 2 — Control plane + registry | Done (4 goals) |
| 3-pre — Distribution seed | Done (4 goals); bridge launcher since proven live |
| 3/4 — Data hierarchy + move script | Superseded by 3-pre (reference in `03-future-phases.md`) |
| **5 — Feature worktrees** | **Parked: draft feature on the board, 5 goals chained 1→5** |
| 6 — Chat scope swap | Not started |
| 7 — UI scoping | Not started |

## How to kick off Phase 5 (the next work)

The board holds feature **"Phase 5: feature worktrees"** (draft) with
5 goals in backlog, chained with depends_on:

1. Features migration: `worktree_path`/`branch`/`base_sha` columns
2. Git-worktree helper module (fixture-repo tests)
3. Coordinator lifecycle hooks + loop-runner workspace resolution
   (includes the dist/source seam fix)
4. Scanner exclusions + loop prompt update
5. End-to-end validation from a dist-launched server

Kick-off procedure: flip the feature to `running`, then move **all
five goals to `todo` at once**. The depends_on chain guarantees
execution order — never promote them one at a time. (Backlog cards are
not schedulable; todo cards are queued and skipped until dependencies
are done.)

The full Phase 5 spec, including the dist/source seam requirements, is
in `03-future-phases.md`.

## Operational gotchas (verified, don't re-discover)

- The user's server hosts the chats; **never stop the running server**
  as part of testing. Use scratch ports and hard timeouts for any test
  server; `data_dir_lock` allows one server per data dir.
- `ralphman/data/` is the live data location; it is gitignored. A
  backup of the data was taken off-machine for disaster recovery.
- The bridge launcher had a cmd quoting bug (fixed, commit b233103):
  `%~dp0` ends with a backslash which quote-escapes and glues
  following arguments. The fix (`%SOURCE_ROOT:~0,-1%`) is documented
  in the launcher's comments — don't remove it.
- Tooling quirks in this workspace: file tools mis-resolve some
  relative paths (verify via shell); PowerShell `$` vars get stripped
  in shell commands (use a `.ps1` file); `%ERRORLEVEL%` is unreliable
  after a cmd pipe.

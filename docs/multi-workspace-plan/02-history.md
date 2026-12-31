# Completed phase detail (historical record)

Phases 0, 1, 2, and 3-pre are DONE. This doc records what was exercised
and learned, for context only — do not treat anything here as pending
work.

## Phase 0 — Dev worktree exercise

`git worktree add` a platform-dev worktree; boot a second server from
it with `--data-dir` pointing at a fresh dir, alongside the live
main-checkout server. Proved the two-server topology with existing
flags. (The worktree has no data dir of its own — data is gitignored —
so `--data-dir` points elsewhere.)

### Findings (exercised 2026-12-18)

Worktree `../ralphman-worktrees/platform` on branch `platform-dev`
(based on master) booted a second server with `--data-dir`
`C:/systems/tmp/platform-dev-data`. Verified: worktree checkout
complete with `src/ralphman/data/` absent; server serves its UI on a
distinct port; chat/tool turns run with cwd inside the worktree
(confirmed via an in-chat `pwd` probe); chat data landed only in the
fresh data dir; `data_dir_lock` did not fire; no `.ralph/` or
`src/ralphman/data/` created inside the worktree.

Friction identified (all since addressed in Phase 2):

1. Port allocation was manual → registry now assigns ports; server
   fails with a clear "port in use" message.
2. Workspace root was implicit → `/api/status` now reports it.
3. Data dir was invisible at runtime → reported by `/api/status`.
4. Chat/loop prompts didn't state the workspace root → `workspace_note`
   render-time injection landed (commit 0ce6292).
5. `.ralph/` followed the code checkout → fixed by decision 10 (now derives from the data dir; see `docs/paths-derivation.md`).
6. `--instance` decoupled from isolation → control plane sets it.

## Phase 1 — Terminology pass

Applied the vocabulary table across docstrings, comments, `AGENTS.md`,
and the loop prompt. Prose-level, mechanical. Also registered the old
loop-prompt default in the stale-refresh list so existing boards
converge to the new wording.

## Phase 2 — Control plane + registry (4 goals, all done)

New minimal server: registry store (name, workspace directory, data
location, `worktree_root`, port), workspace CRUD, switcher UI, and
launching workspace servers. The control plane manages only instances
it launches. Supervision per `workspace-isolation.md`: detached
process groups per instance, per-instance launcher logs in the
`ralphman-launch.log` format, the shared `pid_is_alive` probe, and
delete-refusal while an instance runs.

Commits: 0ce6292 (instance identity), abaa8e8 (registry + CRUD),
a43606f (launch + supervision), ec37f22 (switcher UI).

## Phase 3-pre — Distribution seed (4 goals, all done)

Resolves the source-vs-runtime tension: RalphMan's source checkout is
also the thing that runs, so a launchable distribution artifact
separates "the code I edit" from "the thing I launch."

Shape (the idiomatic Python "portable app", analogous to Node folder +
runtime + launcher):

- **`dist/` folder (gitignored)**: runnable code (`ralphman/` +
  `static/`) plus its own venv. Launcher script matches the existing
  `ralphman.cmd` convention.
- **`build_dist.py` at the repo root**: reproducible code-only build —
  create/refresh `dist/` (wipes it), copy runnable code, build the venv
  from runtime deps only, emit the launcher. Data is copied in
  manually (single user; no build-time coupling to data state).
- **Dependency split**: `pyproject.toml` is the source of truth —
  `[project] dependencies` (runtime: tree-sitter + grammars) and
  `[project.optional-dependencies] dev` (ruff, semgrep, mypy, pytest).
  `requirements.txt` is a thin compatibility shim.
- **Path-model self-containment**: `paths.py` derives APP_DIR/STATIC/
  DATA/ROOT_DIR from its own `__file__`, so a copied tree resolves
  inside itself. Full relative-path migration of persisted board paths
  is deferred to a later phase.

A frozen single-executable (PyInstaller/Nuitka) was deliberately
*rejected* for the seed: runtime deps include compiled C extensions
(tree-sitter grammars) and playwright, and the project runs on Python
3.15 — freezing tools handle these poorly. A true executable can be a
later phase if ever wanted.

### Post-3-pre operational additions (all committed)

- `build_dist.cmd` (6596cee): double-click wrapper around the build.
- `ralphman-shared-data.cmd` (ac3e8e0, fixed in b233103): the bridge
  launcher — runs the dist server with `--root <source>` and
  `--data-dir <source data>` so dist-launched servers edit source and
  share the source data folder. Fixed cmd quoting bug: `%~dp0`'s
  trailing backslash quote-escapes and glues following arguments into
  one; fix is `%SOURCE_ROOT:~0,-1%` (documented in the file).
- Dual-launch validation: dist launch, source recovery launch, lock
  conflict (RC=1 with actionable refusal), and source editability all
  exercised against isolated data dirs on scratch ports.

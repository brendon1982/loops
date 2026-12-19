# Current status (updated 2026-12-20; Phases 5, 6 and 7 completed — relocation done, control plane live)

## Verified live operating model (relocation done; control plane live)

- The **live data dir has been relocated** out of the source tree to an
  arbitrary location (the manual step in `06-data-relocation.md`). The
  source checkout is now just a normal workspace directory; the dist
  artifact can live anywhere.
- **Launch path**: a separate **control-plane process**
  (`ralphman/control_plane.py`, its own `--data-dir` for the registry
  and launcher logs) registers workspaces and launches workspace
  servers as supervised sibling processes; the switcher UI navigates
  to each workspace's UI on its port. The bridge launcher
  `ralphman-shared-data.cmd` was removed once the relocation landed
  (historical: it existed only because the data dir lived inside the
  source tree).
- **Derived launch command** (when an entry declares no explicit
  `launch_command`): `python <server.py> --root <workspace dir>
  --data-dir <data location> --port <port>` — deliberately **no
  `--instance`**: each workspace owns one data location whose files
  carry the default unsuffixed names, so baking in the entry name
  would make the launched server look for `settings-<name>.json` &
  co. and boot empty. The flag stays on `server.py` for manual and
  testing use (named instances are how scratch instances share a data
  dir without colliding).
- **Source-root resolution is explicit in code** (unchanged by the
  relocation): the `source_root` resolver establishes the real checkout
  (`RALPH_SOURCE_ROOT` env wins if it names an existing directory —
  kept indefinitely per user decision, no longer set by any launcher —
  else the `--root` value), features get a worktree on first-goal-wip,
  and the loop runner resolves each card's workspace from its
  feature's `worktree_path` (fallback: the resolved source root).
  `--worktree-root` relocates where worktrees are created. See
  `03-future-phases.md` (spec) and `04-validation.md` (evidence).
- The **source checkout remains the disaster-recovery launch path**:
  if the control-plane launch ever breaks, run the server from source
  directly (`--root <source> --data-dir <relocated data>`). Source is
  never blocked by a broken dist or control plane.
- Build/launch workflow: `build_dist.cmd` (double-click wrapper around
  `build_dist.py`) rebuilds the artifact (stop any server first — its
  venv holds files open) → start the control plane → launch workspace
  instances from the switcher. The data dir is independent of the
  source tree, so rebuilds can never destroy it.
- A control-plane launch shows **two** python `server.py` processes by
  design: the launcher's thin wrapper parent spawns the real listening
  server as a child in its own process group. Neither is a stray.

## Registered final layout (the target the registry now describes)

A registry entry fully declares the final multi-workspace layout, so
the relocated setup is discoverable and launchable from the control
plane:

- **workspace directory** — the ralphman source checkout: a normal
  code workspace, like any other repo the user works on;
- **data location** — wherever the user relocated the data (arbitrary
  path; see `06-data-relocation.md`);
- **dist location** (optional) — the distribution artifact the
  instance runs from; unset means the control plane's own checkout;
- **launch command** (optional) — the declared argv; when unset, the
  control plane derives `python <server.py> --root <workspace dir>
  --data-dir <data location> --port <port>`. The derived command
  deliberately omits `--instance`: each workspace owns one data
  location whose files carry the default unsuffixed names, so baking
  in the entry name would make the launched server look for
  `settings-<name>.json` & co. and boot empty. The flag stays on
  `server.py` for manual/testing use; an entry that genuinely wants a
  named instance declares it through its `launch_command` template.

The switcher shows each entry's declared directories (and the launch
command when set), and the launch manager starts an instance with the
declared command verbatim when one is declared. Verification after a
relocation (sibling manual step): compare the entry's declaration
against reality with `tools/check_registry_drift.py` (or the
`/api/workspaces/<id>/drift` and `/api/workspaces/drift` endpoints)
— exit 0 means the declared layout matches the filesystem.

**The override switches stay.** `--root` / `RALPH_SOURCE_ROOT` are
maintained indefinitely per user decision (they only become redundant
once the control plane is fully done, far future); `--root` is the
workspace-directory designation, and the env-wins-else-flag resolution
is unchanged. The `RALPH_SOURCE_ROOT` env var has no launcher setting
it anymore (the bridge launcher is removed); the mechanism stays for
manual/experimental use.

## Phase completion state

| Phase | State |
|---|---|
| 0 — Dev worktree exercise | Done (findings in `02-history.md`) |
| 1 — Terminology pass | Done |
| 2 — Control plane + registry | Done (4 goals + follow-up: entries describe the final layout — data location, workspace dir, dist location, launch command; drift check `tools/check_registry_drift.py` + drift API endpoints) |
| 3-pre — Distribution seed | Done (4 goals); the bridge launcher (since removed) proved the dist/source seam live |
| 3/4 — Data hierarchy + move script | Superseded by 3-pre (reference in `03-future-phases.md`); move mechanics delivered as `tools/relocate_data.py` + `06-data-relocation.md` — **the live move is done** (data dir relocated out of the source tree) |
| **5 — Feature worktrees** | **Done** (5 goals; validation record in `04-validation.md`) |
| **6 — Chat scope swap** | **Done** (4 goals; validation record in `05-phase6-validation.md`) |
| Follow-up (agreed, deprioritized to the end per user decision) | Prompt-consolidation cleanup (loop-prompt collapse + pipeline-tables drop) → slim board note to mechanics → skills mechanism. Sequence + rationale in `03-future-phases.md`. Deprioritized because the source checkout remains reachable via `--root` (the control plane passes it), so `docs/` stays in reach; they belong to the final-distribution work. |
| **7 — Control-plane extraction** | **Done** (3 goals: `ralphman/control_plane.py` thin process serving registry CRUD/drift/instance-supervision + the switcher UI shell, registry DB and launcher logs in its own `--data-dir`; workspace servers retired the registry routes (404 by construction). Validation record: `07-phase7-validation.md` — scratch-instance launch/supervise/drift/route-split all verified) |
| **8 — UI scoping** | **Done** (audit of the delivered UIs against the contract found no gaps — no behavior change; the UI scoping contract is codified in `03-future-phases.md` Phase 8 and pinned by `test_control_plane.py` + `workspaces.test.js`) |

**`--instance` board isolation is complete** (2026-12-19, commit
`c37f5f5`): the board catalogue carries the instance suffix like the
chat/settings/log files, so instances sharing a data dir see disjoint
boards; goal databases stay shared by card-id uniqueness; the default
no-instance path is unchanged. Contract in `03-future-phases.md`,
validation record in `08-board-instancing-validation.md`.

## Phase 5 outcome (done)

All five goals landed (commits `1e348b0`, `acd9b79`, `65fc71e`,
`56ce330`, `a302400`): features carry the `worktree_path`/`branch`/
`base_sha` triple; the coordinator creates the worktree when a
feature's first goal enters wip; cleanup is explicit-only via the
board API (a feature status change never removes it); scanners and
the loop prompt are worktree-aware; and the end-to-end validation
from a dist-launched server passed all checks (record:
`04-validation.md`).

One incident worth remembering: a loop run crashed mid-goal with an
internal harness `IndexError` and the card failed; the in-progress
work survived in the working tree, and the retry (steered via a card
comment) completed it — uncommitted loop work is recoverable across
a crash.

## Operational gotchas (verified, don't re-discover)

- The user's server hosts the chats; **never stop the running server**
  as part of testing. Use scratch ports and hard timeouts for any test
  server; `data_dir_lock` allows one server per data dir.
- `ralphman/data/` is the live data location; it is gitignored. A
  backup of the data was taken off-machine for disaster recovery.
- **The live data dir has been relocated** out of the source tree
  (manual step completed 2026-12-19; procedure + rollback in
  `06-data-relocation.md`). The bridge launcher that used to bridge
  source/data has been removed — the control plane is the launch path.
- The relocated data dir's files carry the default **unsuffixed**
  names (no `--instance`): the derived launch command omits
  `--instance` for exactly this reason (commit `5a193ad`).
- Tooling quirks in this workspace: file tools mis-resolve some
  relative paths (verify via shell); PowerShell `$` vars get stripped
  in shell commands (use a `.ps1` file); `%ERRORLEVEL%` is unreliable
  after a cmd pipe.
- Bare `python` on PATH can resolve to `dist/.venv`; for ad-hoc
  interpreter work use the system Python explicitly (the canonical
  test entry point `run_tests.py` handles the environment itself).

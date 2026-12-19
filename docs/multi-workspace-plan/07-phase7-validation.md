# Phase 7 — End-to-End Validation: Control Plane Launches and Supervises a Workspace Server

Validation of the Phase 7 control-plane extraction, run end to end
against a **scratch control plane + scratch workspace instance** on a
throwaway data dir and scratch ports. A scripted harness boots
`ralphman/control_plane.py` on its own scratch data dir, registers a
scratch workspace entry, launches the workspace server from the control
plane, checks navigation and supervision, drives the drift check both
ways, and verifies the `/api/workspaces*` route split. Every check
passes; the user's live server and the live data dir were not touched.

**Result: all 39 checks passed** (harness exit 0). Scenario, evidence,
and notes follow. One product fix landed with this validation (the
launcher exit-log line on graceful stop — see Deviations).

## Setup

- Control plane: `python ralphman/control_plane.py --host 127.0.0.1
  --port 8971 --data-dir C:\tmp-p7val\cp-data`, run from the feature
  checkout. Its registry database and the instance's launcher log land
  in that scratch data dir — never in a workspace data location.
- Scratch workspace entry: `p7val-scratch` registered via
  `POST /api/workspaces` with `workspace_directory` / `data_dir` /
  `port` pointing at scratch paths (`C:\tmp-p7val\ws-workspace`,
  `C:\tmp-p7val\ws-data`, port 8972). The workspace directory is a
  throwaway dir containing `server-marker.txt`.
- Scratch directories: all under `C:\tmp-p7val` (outside the repo),
  wiped at harness start so each run begins from an empty registry.
- Environment pinning: the harness rewrites the child `PATH` and
  `PYTHONPATH` so every spawned process resolves `python` and the
  `ralphman`/`shared`/`tools` modules to **this checkout** (see
  Deviations for why).
- Harness: a single scripted Python program (stdlib urllib) that drives
  the whole scenario and prints one `PASS`/`FAIL` line per check. Every
  spawned process is tracked and killed by PID in a `finally` block;
  teardown verifies no listener remains on 8971/8972. The harness lives
  in a gitignored scratch directory and is not part of the repo.

## Scenario and evidence

| # | Check | Evidence |
|---|-------|----------|
| pre | scratch ports free, no dist/ shadowing in repo | Both bind probes free; the feature checkout has no `dist/` directory. |
| 1 | Control plane starts with its own data dir | `GET /api/workspaces` served 200; `cp-data/registry.db` exists; **no** `registry.db` in the workspace data location. |
| 2 | Scratch entry registers | `POST /api/workspaces` → 201; `name`/`workspace_directory`/`data_dir`/`port` round-tripped verbatim; entry id is 32-hex; `PRAGMA user_version` = 2 (the create path wrote the `dist_dir`/`launch_command` columns added by the registry's second migration). |
| 3 | Launch: sibling process serving its UI | `POST /api/workspaces/<id>/start` → 200 with `status=running`, `managed=true`, a `pid` distinct from the control plane's, and the declared port. The instance serves its UI on 8972 (HTTP 200, `<!DOCTYPE html`); the served `/js/workspaces.js` is byte-identical (line-endings normalized) to this checkout's copy — the instance runs this source tree, not a stale shadow. Aggregated `GET /api/workspaces-status` reports the entry running with the same pid. |
| 4 | Switcher navigation | The switcher's navigation seam (`window.location.assign`) fired with `http://127.0.0.1:8972` when the entry was selected — the real `workspaces.js` module, exercised via a Node VM probe with a navigation-seam stub (see Deviations). |
| 5 | Supervision: stop is clean and reported | `POST /api/workspaces/<id>/stop` → stopped; the instance process is gone and port 8972 released; the launcher log carries the launch line (with argv), the stop-requested line, and the exit line (see Deviations for the exit code caveat); the control plane keeps reporting the entry stopped afterwards. |
| 6 | Drift check, both directions | With the declaration matching reality: `tools/check_registry_drift.py` exit 0, per-entry drift API verdict `ok`, registry-wide drift verdict `ok`. With a deliberately wrong `workspace_directory` declaration: the update is accepted (200), the drift tool exits 1 and names the finding, and the drift API reports `drift`. After restoring the correct declaration the tool exits 0 again. |
| 7 | Route split | Against the **workspace server**: `GET /api/workspaces` and `/api/workspaces-status` both 404. Against the **control plane**: both serve 200. The registry routes live only in the control plane. |
| teardown | No strays | Instance stopped for teardown; every spawned PID killed; `netstat` shows no listener on 8971/8972. |

## Deviations and notes

1. **Launcher exit-log fix landed with this validation.** The launch
   manager only wrote the exit line when a graceful stop was escalated
   to a kill; a cleanly terminated instance left the launcher log with
   no exit record. `stop()` now writes the exit line on the graceful
   path as well (comment and docstring updated in the same change).
   This is a product fix, covered by unit tests in
   `ralphman/tests/test_launch_manager.py`, separate from this record.
2. **Windows exit code after a graceful stop.** On Windows the
   graceful stop path escalates to `TerminateProcess`, so the launcher's
   recorded exit code is 1 even though the shutdown was clean. The
   check therefore asserts the exit **line** is present (launch,
   stop-requested, exit), not that the code is 0. Platform caveat, not
   a product defect.
3. **Switcher navigation validated via a Node VM probe, not a browser
   click.** The harness loads the real `workspaces.js` in Node with a
   minimal DOM stub and a `window.location.assign` seam, then invokes
   the selection handler and asserts the assigned URL is the instance's
   UI URL on its port. The click-to-assign path is fully exercised; a
   live browser was out of scope for a scratch-data validation (and a
   browser pointed at a scratch instance would still be one manual
   step the user can repeat on the live setup later).
4. **Environment shadowing on this machine.** The machine-level
   `PYTHONPATH`/`PATH` can resolve `python` and the `ralphman` package
   to a stale `dist/` copy. The harness pins the child environment to
   this checkout (PATH: the running interpreter's directory wins;
   PYTHONPATH: this checkout's module roots) and asserts the served
   shell matches this checkout's files. This is a runner-environment
   caveat, not a product bug: the control plane launches with the
   declared argv and inherits its environment.
5. **Isolation.** The live `ralphman/data/` directory was never read
   or written; scratch ports 8971/8972 were verified free before the
   run and free after teardown; every spawned process was killed by
   PID. The harness itself is scratch-only (gitignored) and was not
   committed.

## Conclusion

The Phase 7 control plane works as designed end to end on a scratch
instance: it keeps its registry in its own data dir, registers and
launches workspace instances as supervised sibling processes, reports
their state, navigates to their UIs from the switcher, stops them
cleanly with a full launcher-log trail, and exposes the drift check
that verifies a declaration against the filesystem in both directions.
Workspace servers no longer answer the registry routes. The remaining
steps are the user's: relocate the live data dir
(`06-data-relocation.md`) and register the live workspace in the live
registry.
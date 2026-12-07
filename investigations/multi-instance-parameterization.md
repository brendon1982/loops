# Investigation: fully parameterizing the loop program for multiple concurrent instances

**Date:** 2026-12-07
**Goal:** Investigate the work required to fully parameterize the loop program
(`ralph.py` + feeder + RalphMan) with all of the files it uses, so that in
theory multiple loop programs could be run at once.

## 1. What "the loop program" is

The system has three layers, each of which touches files on disk:

| Layer | Entry point | Role |
|---|---|---|
| Loop | `ralph.py` (via `ralph.cmd` / `ralph.sh`) | Runs one goal to completion |
| Feeder | `ralph_feeder.py` (via `ralph_feeder.cmd` / `.sh`) | Watches `goals/`, promotes goal files to `GOAL.md`, launches the loop |
| UI | `ralphman/server.py` | Web UI: goals CRUD, feeder start/stop, settings, current-loop view, run history |

## 2. Complete inventory of files the loop program uses

### 2.1 Files read or written by `ralph.py` (all resolved against the workspace)

| File | Access | Where in code |
|---|---|---|
| `PROMPT.md` | read (system prompt base) | `main()` -> `build_system_prompt()` |
| `GOAL.md` | read (goal text; `--goal` overrides) | `build_system_prompt()` |
| `PROGRESS.md` | read + appended (stuck/blocked notes) | `build_system_prompt()`, `append_progress_section()` |
| `.ralph/<run-id>/config.json` | written | `main()` |
| `.ralph/<run-id>/iter-NN.system.txt` | written | `main()` |
| `.ralph/<run-id>/iter-NN.jsonl` | written (event log) | `run_iteration()` |

The run-id is `datetime.now().strftime("%Y%m%d-%H%M%S-%f")` - microsecond
precision, so two loops started in the same second in the *same* workspace
still get distinct run directories. This is already safe.

### 2.2 Files used by the tools (`tools/*.py`)

All four tools (`run_command`, `read_file`, `write_file`, `edit_file`) take a
`workspace: Path` parameter and confine file access to it
(`target.relative_to(workspace.resolve())`). `run_command` runs the shell with
`cwd=workspace`. **No shared state** - fully parameterized already.

### 2.3 Files used by `ralph_feeder.py` (all resolved against the feeder's own directory)

| File | Access | Constant |
|---|---|---|
| `goals/` | list + move (queue) | `GOALS_DIR` |
| `GOAL.md` | overwritten by `promote_goal_file()` | `GOAL_FILE` |
| `ralphman/settings.json` | read before every loop | `loop_settings.SETTINGS_FILE` |
| `ralphman/loop.pid` | written/cleared around each loop | `LOOP_PID_FILE` |
| `ralphman/feeder.log` | written (stdout of the feeder process) | opened by `server.py` |
| `ralphman/feeder.pid` | written/cleared | `server.py` |

### 2.4 Files used by `ralphman/server.py`

| File | Access | Constant |
|---|---|---|
| `goals/` | CRUD | `GOALS_DIR` |
| `GOAL.md`, `PROGRESS.md` | read (Current Loop view) | `GOAL_FILE`, `PROGRESS_FILE` |
| `.ralph/` | list run folders (history view) | `RUNS_DIR` |
| `ralphman/settings.json` | GET/POST `/api/settings` | `settings.SETTINGS_FILE` |
| `ralphman/feeder.log`, `feeder.pid`, `loop.pid` | read/truncate/write | module constants |

### 2.5 Environment variables

| Variable | Used by | Conflict risk |
|---|---|---|
| `RALPH_MODEL`, `RALPH_BASE_URL`, `RALPH_MAX_ITERATIONS`, `RALPH_MAX_STEPS`, `RALPH_COMMAND_TIMEOUT`, `RALPH_MAX_OUTPUT`, `RALPH_INTERVAL` | `ralph.py` defaults | Only if two instances share an environment; CLI flags (fed by the feeder from `settings.json`) already override them |
| `RALPH_API_KEY` / `OPENAI_API_KEY` | `ralph.py` | Shared secret - fine for multiple instances |
| `RALPH_SHELL` | `tools/run_command.py` | Optional override - fine |
| `PYTHONUNBUFFERED` | feeder/server | Benign |

## 3. What is already parameterized (works today)

1. **`ralph.py --workspace <dir>`** - the loop program is *already* fully
   parameterized with respect to its files. Given a workspace directory, it
   reads `PROMPT.md`/`GOAL.md`/`PROGRESS.md` from there and writes run logs to
   `<workspace>/.ralph/`. Two loops with different `--workspace` values share
   nothing.
2. **The tools** are workspace-scoped and path-confined.
3. **Run directories** are microsecond-unique.
4. **Settings** are re-read per loop, so per-instance settings are possible if
   the settings file itself is parameterized.

## 4. What blocks running multiple instances today

### Blocker A - the feeder hard-codes a single root layout
`ralph_feeder.py` derives `ROOT`, `GOALS_DIR`, `GOAL_FILE`, `RALPH_CMD` from
its own file location and launches `ralph.cmd` with `cwd=ROOT` and **no
`--workspace` flag**, so the loop always uses the feeder's directory. There is
no way to point a feeder (and its loop) at a different workspace.

### Blocker B - single-instance singleton files
These paths are fixed and would collide between two feeders/loops:

* `ralphman/loop.pid` - the second instance would overwrite the first's pid
  file; `server.py`'s stop logic would then kill the wrong loop.
* `ralphman/feeder.pid`, `ralphman/feeder.log` - same problem for the feeder.
* `ralphman/settings.json` - one global settings file; two instances cannot
  have different loop settings.

### Blocker C - RalphMan server is single-root
`server.py` hard-codes `ROOT_DIR` (its parent), `GOALS_DIR`, `RUNS_DIR`,
`GOAL_FILE`, `PROGRESS_FILE`, and the pid/log files. One server can only see
one workspace. The default port (8000) is a CLI arg already, so port
collisions are handled, but nothing else is.

### Blocker D - the goal queue is global
`goals/` is a single shared folder. Even with per-instance workspaces, two
feeders would race to promote from the same queue.

## 5. Recommended design

### Option 1 (minimal): one workspace per loop instance, one feeder per workspace

Parameterize the feeder and the loop launch, keep one RalphMan server but make
it instance-aware:

1. **Feeder CLI:** add `--workspace <dir>` (and `--goals <dir>`) to
   `ralph_feeder.py`; default to the current behaviour (script directory).
   All feeder constants become per-instance values derived from that root.
2. **Feeder passes `--workspace`:** `run_ralph_loop()` appends
   `--workspace <root>` to the `ralph.cmd` invocation. `ralph.py` needs no
   change - it already supports the flag.
3. **Instance-suffixed singleton files:** name pid/log files per instance,
   e.g. `ralphman/feeder-<name>.pid`, `ralphman/loop-<name>.pid`,
   `ralphman/feeder-<name>.log`, where `<name>` is derived from the workspace
   (e.g. directory basename) or an explicit `--instance <name>` flag.
4. **Per-instance settings:** `ralphman/settings-<name>.json`, selected by the
   feeder's `--instance` flag; `settings.py` already takes a `path` argument
   on `load_settings()`/`save_settings()`, so only the callers need updating.
5. **RalphMan:** add `--root <dir>` (or a list of roots) to `server.py`; the
   goals CRUD, current-loop view, run history and settings endpoints take the
   root/instance as a path parameter or query string. Alternatively run one
   server per instance on different ports (zero code change beyond items 1-4,
   since the server is already `--port`-parameterized).

**Effort:** small-to-medium. `ralph.py` and `tools/` need **no changes**.
Changes are confined to `ralph_feeder.py` (~30 lines), `ralphman/settings.py`
callers (~10 lines), and optionally `ralphman/server.py` (~50-100 lines if
multi-root, ~0 if one server per instance).

### Option 2 (heavier): a supervisor that manages N instances

A single process that spawns/monitors N (feeder, loop) pairs, each with its
own workspace, goals dir, settings file and pid/log files. More capable
(start/stop per instance from one UI) but significantly more work in
`server.py` and the UI. Only worth doing after Option 1 exists.

## 6. Risks and gotchas

* **Git:** the prompt tells the model that state persists "through git". If
  each workspace is a separate directory, each needs its own `.git` (or they
  share one repo and can conflict on commits). Recommend one repo per
  workspace.
* **Model endpoint concurrency:** multiple loops hammering the same
  `base_url` may hit rate limits; `api_request()` already retries with
  backoff on 429/5xx, so this degrades gracefully.
* **`--goal` override vs `GOAL.md`:** unaffected - both are workspace-relative.
* **Windows process groups:** `server.py` uses `CREATE_NEW_PROCESS_GROUP` for
  the feeder; per-instance spawning must keep this so stop logic still works.
* **Temp files:** `run_command` uses `tempfile.TemporaryFile()` (OS-managed,
  unique) and `settings.save_settings` uses `mkstemp` - no collisions.
* **`loop.pid` semantics:** today the feeder writes the *feeder's* pid into
  `loop.pid` at start and the *loop's* pid while a loop runs. Per-instance
  naming must preserve this two-phase behaviour.

## 7. Conclusion

The loop program itself (`ralph.py` + `tools/`) is **already fully
parameterized** via `--workspace`. The work required for multiple concurrent
instances is entirely in the surrounding layers:

1. Add `--workspace`/`--instance` to `ralph_feeder.py` and pass
   `--workspace` through to `ralph.cmd` (small).
2. Instance-suffix the singleton files (`loop.pid`, `feeder.pid`,
   `feeder.log`, `settings.json`) (small).
3. Either run one RalphMan server per instance (no server change) or make
   `server.py` multi-root (medium).

Estimated total: roughly 100-200 lines of changes across `ralph_feeder.py`,
`ralphman/settings.py` callers and (optionally) `ralphman/server.py`, with no
changes to `ralph.py` or the tools.
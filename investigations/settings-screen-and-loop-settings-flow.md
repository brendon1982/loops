# Investigation: Exposing loop settings in a RalphMan settings screen and flowing them through the feeder

Date: this iteration
Goal: "Investigate how to improve RalphMan so that the settings available for the
loop program are exposed in a settings screen, and how they can be flowed through
when the feeder launches a loop."

## 1. What settings exist today

The loop program is `ralph.py`. Its full settings surface is defined in
`parse_args()` (ralph.py, lines ~110-170). Every setting already has a
CLI flag and, for most, an environment-variable default:

| Setting            | CLI flag            | Env var                  | Default | Notes |
|--------------------|---------------------|--------------------------|---------|-------|
| Goal override      | `--goal`            | -                        | none    | Overrides GOAL.md content for the run |
| Workspace          | `--workspace`       | -                        | cwd     | Directory the loop operates in |
| Model              | `--model`           | `RALPH_MODEL`            | first model from `/v1/models` | |
| API base URL       | `--base-url`        | `RALPH_BASE_URL`         | `http://127.0.0.1:8080/v1` | |
| API key            | (no flag)           | `RALPH_API_KEY` / `OPENAI_API_KEY` | empty | Read from env only in `main()` |
| Max iterations     | `--max-iterations`  | `RALPH_MAX_ITERATIONS`   | 10      | Outer fresh-context iterations |
| Max steps          | `--max-steps`       | `RALPH_MAX_STEPS`        | 25      | Model/tool turns per iteration |
| Command timeout    | `--command-timeout` | `RALPH_COMMAND_TIMEOUT`  | 120 s   | Per shell command |
| Max output         | `--max-output`      | `RALPH_MAX_OUTPUT`       | 8000 B  | Command-output cap returned to the model |
| Interval           | `--interval`        | `RALPH_INTERVAL`         | 1 s     | Sleep between iterations |
| Verbose            | `--verbose`         | -                        | off     | Print full output |

`ralph.py` also has hard-coded constants that are *not* settings today but
could be promoted later: `DUPLICATE_WARN_AT/BLOCK_AT/STOP_AT` (duplicate
detection thresholds) and `max_tokens: 4096` / `temperature: 0` in `chat()`.

Validation already exists in `parse_args()` (min values for iterations,
steps, timeout, output), so a settings screen can reuse the same rules.

## 2. How the feeder launches a loop today

Chain: **RalphMan UI -> `server.py` -> `ralph_feeder.py` -> `ralph.cmd` -> `ralph.py`**

* `ralphman/server.py :: feeder_start()` spawns
  `[sys.executable, "-u", FEEDER_SCRIPT]` with `cwd=ROOT_DIR` and **no
  arguments** - the feeder currently has no settings at all.
* `ralph_feeder.py :: run_ralph_loop()` spawns
  `["cmd", "/c", RALPH_CMD]` (Windows) with **no arguments**.
  `ralph.cmd` hard-codes `--max-iterations 100 --max-steps 250
  --max-output 102400 --verbose` and forwards `%*` (extra args) last.
  `ralph.sh` (Unix) has no hard-coded flags and forwards `"$@"`.
* Because `ralph.cmd` appends `%*` after its own flags, and argparse takes
  the *last* occurrence of a repeated flag, **extra CLI flags passed
  through the chain already override the hard-coded ones**. This is the
  key enabler: no changes to `ralph.py` are needed to accept overrides.
* The feeder also inherits the server's environment, so
  `RALPH_*` env vars set by `server.py` would flow to `ralph.py`
  automatically (env vars are the *default*, CLI flags win).

## 3. Recommended design

### 3.1 Settings storage: `ralphman/settings.json`

A single JSON file next to `feeder.pid`/`loop.pid`:

```json
{
  "model": "",
  "baseUrl": "http://127.0.0.1:8080/v1",
  "maxIterations": 100,
  "maxSteps": 250,
  "commandTimeout": 120,
  "maxOutput": 102400,
  "interval": 1,
  "verbose": true
}
```

* Loaded by `server.py` at startup; missing file = built-in defaults
  (the values `ralph.cmd` hard-codes, so behaviour is unchanged).
* Written atomically (write temp + `os.replace`) on save.
* `workspace` and `goal` are deliberately excluded: the workspace is the
  RalphMan root and the goal comes from the goals folder / GOAL.md.
* The API key stays in the environment (`RALPH_API_KEY`); it should not
  be stored in a JSON file the UI serves. If it must be settable, keep it
  in a separate, never-returned field or an env file.

### 3.2 New API endpoints in `server.py`

| Method | Path                | Purpose |
|--------|---------------------|---------|
| GET    | `/api/settings`     | Return current settings (with defaults merged in) |
| PUT    | `/api/settings`     | Validate + save settings; reject while feeder is running (or apply to next loop) |

Validation mirrors `ralph.py`'s `parse_args()` rules:
`maxIterations >= 1`, `maxSteps >= 1`, `commandTimeout > 0`,
`maxOutput >= 500`, `interval >= 0`, `baseUrl` must parse as a URL,
`model` may be empty (auto-resolve).

### 3.3 Flow-through: feeder -> loop

Two viable mechanisms; **CLI flags are recommended** because they are
explicit, visible in the process list, and already supported end-to-end:

1. **CLI flags (recommended).**
   * `server.py :: feeder_start()` reads `settings.json` and passes them
     to the feeder: `[sys.executable, "-u", FEEDER_SCRIPT,
     "--max-iterations", str(s["maxIterations"]), ...]`.
   * `ralph_feeder.py` gains a small `parse_args()` that accepts the same
     flags (or a single `--ralph-args "<flags>"` passthrough string) and
     appends them to the `ralph.cmd` invocation in `run_ralph_loop()`:
     `subprocess.Popen(["cmd", "/c", RALPH_CMD, *extra_args])`.
     Because `ralph.cmd` ends with `%*`, the flags land after its
     hard-coded ones and win.
   * Alternative within this option: the feeder reads `settings.json`
     itself (single source of truth, no server-side plumbing) and builds
     the flag list. Slightly better: settings changes then apply to the
     *next* loop without restarting the feeder.
2. **Environment variables.** `feeder_start()` injects `RALPH_MODEL`,
   `RALPH_MAX_ITERATIONS`, etc. into the `env` dict it already builds.
   Zero code changes in the feeder, but silently overridden by any
   hard-coded flag in `ralph.cmd` (env vars are only defaults), so
   `ralph.cmd` would need its hard-coded flags removed first.

Recommendation: option 1 with the feeder reading `settings.json`
directly, plus removing the hard-coded flags from `ralph.cmd` (or keeping
them as fallbacks - harmless since passed flags override).

### 3.4 Settings screen in the UI

* New side-menu item **"Settings"** (`data-view="settings"`), following
  the exact pattern of the existing "Current Loop" view:
  * `static/index.html`: nav button + `#settings-view` section with a
    form (model, base URL, max iterations, max steps, command timeout,
    max output, interval, verbose checkbox) and Save / Reset buttons.
  * `static/js/nav.js`: add `"settings"` to `VIEWS`.
  * `static/js/api.js`: `api.settings()` (GET) and `api.saveSettings()`
    (PUT).
  * `static/js/settings.js`: new module - load, render, validate
    client-side (same rules as server), save, show errors.
  * `static/js/main.js`: wire the view, refresh on activation.
  * `static/css/layout.css`: form styling (two-column label/input grid).
* Show the *effective* settings of the currently running loop too:
  each run already writes `.ralph/<run-id>/config.json` with
  `base_url`, `model`, `max_iterations`, `max_steps`, `command_timeout`,
  `max_output` - the Logs view can surface this, or the settings screen
  can display it read-only when a loop is running.

### 3.5 Testing plan

* `ralphman/tests/settings.test.js`: form renders, GET populates fields,
  Save issues PUT with the right payload, validation errors shown,
  Reset restores defaults (harness DSL, like `current-loop.test.js`).
* `ralphman/tests/nav.test.js`: add the new view to the map.
* Python side: a small `test_settings.py` (or extend `test_ralph.py`)
  covering settings load/save/validation and the flag-list builder in
  the feeder.
* Manual smoke test: start server, change settings, queue a goal, verify
  `.ralph/<run>/config.json` reflects the new values.

## 4. Effort estimate / order of work

1. `settings.json` helpers + `/api/settings` GET/PUT in `server.py` (small).
2. Feeder flag passthrough: `ralph_feeder.py` reads settings and appends
   flags to the `ralph.cmd` call (small).
3. UI: nav entry, `settings.js` module, form markup + CSS (medium).
4. Tests + README updates (small).

No changes to `ralph.py` are required - its CLI/env surface is already
sufficient. Optional follow-ups: promote the duplicate-detection
thresholds and `max_tokens`/`temperature` to settings, and add a
"workspace" setting if multi-workspace support is ever wanted.

## 5. Risks / open questions

* **Settings while a loop runs**: decide whether PUT is rejected while
  the feeder is running (simplest) or applied to the next loop
  (feeder-reads-file design gives this for free).
* **API key**: must not be echoed by GET `/api/settings`; keep it env-only.
* **ralph.cmd hard-coded flags**: keep as defaults or remove; either way
  passed flags override, but removing them makes the settings screen the
  single source of truth.
* **Unix parity**: `ralph.sh` forwards `"$@"` already, so the same flag
  flow works on both platforms once the feeder passes args.
# Goal 10: Introduce settings for all tools

## Context

The loop's tools (`tools/run_command.py`, `tools/read_file.py`,
`tools/write_file.py`, `tools/edit_file.py`) and the model client
(`ralph/api.py`) contain a mix of hard-coded constants and values that
are already configurable through *some* channels but not others. The
configuration surface is currently inconsistent:

- `ralph/cli.py` exposes flags + `RALPH_*` env vars for some values
  (`--command-timeout`, `--max-output`, ...).
- `ralph2/settings.py` (`Settings`) carries a parallel set of knobs for
  the ralph2 engine.
- `ralphman/settings.py` (`DEFAULTS` / `settings.json`) is the UI-facing
  source of truth the feeder passes to `ralph.cmd`.
- Several tool-level values are hard-coded in the tool modules with no
  way to configure them at all.

This goal reviews every tool and the model client for values that might
need to be configured, introduces them as settings, and unifies the
configuration flow so there is one source of truth per value.

## Hard constraints

- Do NOT modify `ralph_feeder.py` or the `goals/` folder contents.
- Dependency-free: Python stdlib only.
- Backwards compatible: existing settings files, CLI flags, and env vars
  must keep working. New settings get sensible defaults equal to the
  current hard-coded values, so behaviour is unchanged when nothing is
  configured.
- All existing tests must pass; add tests for every new setting.

## What to do

### 1. Review the tools and catalogue configurable values

Go through each tool module and the API client. The review must at least
cover (verify each one, and add anything else you find):

**`tools/run_command.py`**
- `timeout` — already a setting (`commandTimeout` / `--command-timeout`);
  verify it flows through every entry point (CLI, ralph2 engine,
  feeder).
- `max_output` — already a setting (`maxOutput` / `--max-output`); same
  verification.
- Poll interval while a subprocess is in flight (currently `0.25`s).
- Grace-period timeouts when killing a process tree (currently `5`s
  after terminate, `10`s for the `taskkill` call itself).
- The head/tail split ratio for truncated output (currently
  `max_output // 3` for the head).

**`tools/read_file.py`**
- `DEFAULT_MAX_BYTES` (currently `8000`) — should default to the
  configured `max_output` rather than a module constant when the caller
  does not supply one.
- Any other limits worth exposing (e.g. a maximum line count).

**`tools/write_file.py`**
- A maximum file size for a single write (currently unbounded). A
  `max_write_size` setting protects against the model attempting
  multi-megabyte writes in one call.

**`tools/edit_file.py`**
- A maximum number of hunks per call, and/or a maximum content size, if
  the review finds the tool can be abused with very large payloads.

**`ralph/api.py` (model client)**
- `max_tokens` — now a `Settings` knob; make sure it also flows through
  the CLI and the RalphMan settings file.
- `temperature` (currently hard-coded `0`) and `tool_choice` (currently
  hard-coded `"auto"`) — expose as settings if the review concludes they
  are worth configuring; document the decision either way.

For each value, decide: is it worth configuring? If yes, add it; if no,
note why in the PR/commit message. The point is a *reviewed* set, not
"everything becomes a setting".

### 2. Introduce the new settings

- Add each accepted value to `ralph2/settings.py` (`Settings`) with a
  default equal to today's hard-coded value.
- Add the matching key to `ralphman/settings.py` (`DEFAULTS`,
  validation rules, and the settings UI payload in `ralphman/server.py`
  if the UI renders loop settings).
- Add the matching CLI flag + `RALPH_*` env var in `ralph/cli.py` where
  the CLI is the entry point.
- Flow each value through `tools/registry.py` `execute_tool()` so the
  tool modules receive it as a parameter instead of reading a module
  constant. Tool functions keep their current defaults so direct callers
  (and tests) are unaffected.

### 3. Unify the configuration flow

- `ralphman/settings.py` remains the single source of truth for the
  feeder path; `ralph2/settings.py` for the engine path; the CLI flags
  for the standalone path. Document in the module docstrings which
  channel owns which values, and make sure the feeder passes every new
  setting through to the loop (check `ralph_feeder.py`'s flag list — if
  it needs new flags, that is an allowed exception to the "do not
  modify" constraint above; call it out explicitly in the commit).
- A settings key that exists in one channel but not another must fail
  loudly in tests, not silently.

### 4. Tests

- Unit tests per new setting: default value, override value, and
  validation (out-of-range rejected).
- An end-to-end-ish test that a settings change (e.g. a smaller
  `max_write_size`) actually changes tool behaviour through
  `execute_tool()`.
- Existing tests must pass unchanged.

## Definition of done

- Every tool and the model client has been reviewed; the set of new
  settings is justified (or the rejection is documented).
- New settings work through all three configuration channels
  (settings.json, Settings dataclass, CLI flags/env vars).
- Defaults preserve today's behaviour exactly.
- All tests pass.

# Goal 54: Surface search settings — skip dirs, search defaults, and line threshold in the settings screen

Depends on goals 52 and 53 (the byte budget and line truncation). Do not
start until both are done, so the settings flow through to a tool that
already has the right shape.

## The problem

`search_file` behaviour is partly controlled by hard-coded module constants
that no user can change:

- `SKIP_DIRS = {".git", "__pycache__", "node_modules"}` (`tools/search_file.py`)
  — there is no way to exclude data/log directories like `.ralph` (79 MB of
  JSONL logs in this workspace) from workspace-wide searches.
- `DEFAULT_CONTEXT_LINES = 5` and `DEFAULT_MAX_MATCHES = 20` — fixed for
  every search.
- The per-line truncation threshold from goal 53 (~500 chars, named module
  constant) — fixed for every search.

The RalphMan settings screen (`ralphman/settings.py` DEFAULTS + the form in
`ralphman/static/index.html` + `static/js/settings.js`) surfaces only the
eight loop settings (model, base URL, max iterations, max steps, command
timeout, max output, interval, verbose). The search knobs are invisible.

## What to build

1. **New settings in `ralphman/settings.py`:**
   - `searchSkipDirs`: list of directory names to skip during recursion
     (default: `[".git", "__pycache__", "node_modules", ".ralph"]` — the
     current three plus `.ralph`, which is the directory that caused the
     original context blowup). Validation: must be a list of non-empty
     strings; empty list is allowed (skip nothing).
   - `searchContextLines`: integer, default 5, minimum 0.
   - `searchMaxMatches`: integer, default 20, minimum 1.
   - `searchLineMaxChars`: integer, default 500, minimum 50 — the per-line
     truncation threshold from goal 53 (the value goal 53 introduces as a
     named module constant becomes the default for this setting).
   - Add all four to `DEFAULTS` and to `build_ralph_args` as new CLI flags
     (`--search-skip-dirs` comma-separated, `--search-context-lines`,
     `--search-max-matches`, `--search-line-max-chars`).

2. **New CLI flags in `ralph.py` `parse_args()`:** the four flags above,
   with `RALPH_SEARCH_SKIP_DIRS` / `RALPH_SEARCH_CONTEXT_LINES` /
   `RALPH_SEARCH_MAX_MATCHES` / `RALPH_SEARCH_LINE_MAX_CHARS` env-var
   defaults, validated with the same
   `parser.error` style as the existing flags. Record them in the run's
   `config.json` alongside the other settings.

3. **Flow through `tools/core.py` into `search_file`:** pass the skip dirs,
   context-lines default, max-matches default, and line-truncation threshold
   into the tool call as defaults (the model's per-call arguments still win
   when supplied — these only replace the module constants). The threshold
   replaces goal 53's module constant as the effective value. `tools/search_file.py`
   gains the corresponding parameters; the module constants stay as the
   no-setting fallback, exactly like the `max_bytes` pattern from goal 52.

4. **Settings screen:** add the three fields to the form in
   `index.html`, render/collect/validate them in `static/js/settings.js`
   (same client-side rules as the server), and update
   `ralphman/tests/settings.test.js` accordingly.

5. **Tests:**
   - `ralphman/tests/test_settings.py`: defaults, validation (bad types,
     out-of-range), `build_ralph_args` includes the new flags;
   - `tools/test_search_file.py`: a custom line threshold truncates at the
     configured length (goal 53's tests keep passing with the default);
   - `ralph.py` tests (or `test_ralph.py`): the new flags parse and validate;
   - `tools/test_search_file.py`: a custom skip-dirs list excludes those
     directories from recursion; custom context/match defaults are used when
     the model does not pass arguments;
   - `ralphman/tests/settings.test.js`: the new fields render, save, and
     validate.

## Constraints

- The model's per-call `context_lines` / `max_matches` arguments always
  override the settings; settings only change the defaults.
- Follow the existing settings patterns exactly (DEFAULTS, validate,
  build_ralph_args, form, settings.js, tests) — no new mechanisms.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- The settings screen shows and saves skip dirs, default context lines,
  default max matches, and the line-truncation threshold; changes flow
  through the feeder to the next loop.
- `.ralph` (and any user-listed directory) is excluded from workspace-wide
  `search_file` recursion by default.
- No search behaviour constant remains hard-coded that the user would
  reasonably want to adjust.
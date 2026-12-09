# Progress

## Goal 10 — settings for all tools

### Iteration 1 — review complete; tool layer + Settings dataclass done

**Review outcome** (decisions to carry into the commit message):
- Accepted as new settings: `pollInterval` (0.25s), `killGraceTimeout` (5s),
  `taskkillTimeout` (10s), `maxWriteSize` (1_000_000), `maxEditHunks` (50),
  `maxTokens` (16384 — now flows through CLI + settings.json too).
- Rejected: head/tail split ratio (cosmetic), read_file max line count
  (byte cap already bounds output), `temperature`/`tool_choice` (deliberately
  fixed at 0/"auto" for deterministic tool use).
- Verified: commandTimeout/maxOutput already flow through CLI, ralph2
  engine, feeder (build_ralph_args), and chat engine.

**Done this iteration:**
1. `tools/run_command.py`: `poll_interval`, `kill_grace_timeout`,
   `taskkill_timeout` params (defaults = old hard-coded values); `kill_tree`
   takes `taskkill_timeout`.
2. `tools/write_file.py`: `max_write_size` param + `DEFAULT_MAX_WRITE_SIZE`
   (1 MB) with error message on overflow.
3. `tools/edit_file.py`: `max_hunks` param + `DEFAULT_MAX_HUNKS` (50).
4. `tools/registry.py`: `execute_tool()` accepts all five new keyword
   params (defaults from the tool modules) and forwards them.
5. `ralph2/settings.py`: new fields (`poll_interval`, `kill_grace_timeout`,
   `taskkill_timeout`, `max_write_size`, `max_edit_hunks`) with defaults
   imported from the tool modules; docstring documents channel ownership
   (engine path / feeder path / CLI) and the parity-test requirement.
   NOTE: a leftover `read_max_bytes` field + `DEFAULT_MAX_BYTES` import
   remains at the end of the file — the removal edit failed (find-text
   mismatch); remove it first thing next iteration (read_file's cap is
   `max_output` by design, no separate setting).

**Not yet done (next iteration, in order):**
1. Remove the stray `read_max_bytes` field/import from `ralph2/settings.py`.
2. `ralph/cli.py`: add `--max-tokens` (RALPH_MAX_TOKENS), `--poll-interval`
   (RALPH_POLL_INTERVAL), `--kill-grace-timeout` (RALPH_KILL_GRACE_TIMEOUT),
   `--taskkill-timeout` (RALPH_TASKKILL_TIMEOUT), `--max-write-size`
   (RALPH_MAX_WRITE_SIZE), `--max-edit-hunks` (RALPH_MAX_EDIT_HUNKS) +
   validation.
3. Flow through `ralph/main.py` (config.json + run_iteration kwargs) and
   `ralph/iteration.py` (execute_tool call); `ralph2/engine.py` execute_tool
   call; `ralph/api.py` chat() temperature/tool_choice/max_tokens params.
4. `ralphman/settings.py`: DEFAULTS keys (pollInterval, killGraceTimeout,
   taskkillTimeout, maxWriteSize, maxEditHunks, maxTokens), validation,
   `build_ralph_args`, docstring.
5. `ralphman/server.py` `_build_loop_settings` + chat-turn kwargs;
   `ralphman/chat_engine.py` new kwargs; `ralphman/log_exporter.py`
   `_CONFIG_KEYS`/`_SETTINGS_KEY_FOR`.
6. UI: `view-settings.html` fields + `settings.js` render/collect/validate +
   `settings.test.js` updates.
7. Tests: tools (new params), channel-parity test (Settings fields vs
   ralphman DEFAULTS vs CLI flags — fail loudly), engine e2e (small
   max_write_size via execute_tool), CLI parse tests, chat engine kwargs.
8. Run full test suites (python -m unittest discover + node ralphman/tests).

**State:** workspace has uncommitted changes in tools/ and ralph2/settings.py
only; no tests run yet this iteration.

### Iteration 2 — all three configuration channels wired; UI updated

**Done this iteration:**
1. Removed the stray `read_max_bytes` field from `ralph2/settings.py`
   (file is CRLF — used a line-based Python edit; module loads, defaults OK).
2. `ralph/cli.py`: added `--max-tokens` (RALPH_MAX_TOKENS), `--poll-interval`
   (RALPH_POLL_INTERVAL), `--kill-grace-timeout` (RALPH_KILL_GRACE_TIMEOUT),
   `--taskkill-timeout` (RALPH_TASKKILL_TIMEOUT), `--max-write-size`
   (RALPH_MAX_WRITE_SIZE), `--max-edit-hunks` (RALPH_MAX_EDIT_HUNKS), with
   range validation matching ralphman rules.
3. `ralph/api.py`: `chat()` gained `temperature`/`tool_choice` params with
   `DEFAULT_TEMPERATURE=0` / `DEFAULT_TOOL_CHOICE="auto"` and a comment
   documenting the decision NOT to expose them as settings.
4. `ralph/iteration.py`: `run_iteration()` gained optional kwargs
   (`max_tokens`, `poll_interval`, `kill_grace_timeout`, `taskkill_timeout`,
   `max_write_size`, `max_edit_hunks`), all defaulting to None so existing
   test fakes (4-positional-arg `chat`, `execute_tool` without new kwargs)
   keep working; kwargs are forwarded conditionally.
5. `ralph/main.py`: config.json + `run_iteration` call now pass all six
   new values.
6. `ralph2/engine.py`: `execute_tool` call forwards the five new Settings
   fields.
7. `ralphman/settings.py`: DEFAULTS + `_INT_FIELDS`/`_FLOAT_FIELDS` +
   range validation + `build_ralph_args` flags for all six keys; docstring
   documents channel ownership and the parity-test requirement.
8. `ralphman/server.py`: `_build_loop_settings` maps the six new keys onto
   `Settings`; chat-turn call passes the six new kwargs.
9. `ralphman/chat_engine.py`: `run_chat_turn` gained the six optional
   kwargs (default None), forwarded to `chat_fn` (max_tokens) and
   `execute_tool` (the five tool knobs).
10. `ralphman/log_exporter.py`: `_CONFIG_KEYS`, the Settings-population
    loop, the exported config dict, and `_SETTINGS_KEY_FOR` extended with
    the six new keys.
11. UI: `view-settings.html` (six new inputs), `main.js` (el map),
    `settings.js` (render/collect/validate), `settings.test.js` (SETTINGS
    fixture, el map, populate assertions, six validation tests, one
    save-payload test).

**Not yet done (next iteration, in order):**
1. Python tests: new tool-param tests (poll_interval etc. via
   `execute_tool`), channel-parity test in `ralphman/tests/test_settings.py`
   (Settings fields vs ralphman DEFAULTS vs CLI flags — fail loudly),
   engine e2e (small `max_write_size` through `execute_tool`), CLI parse
   tests for the new flags, chat-engine kwargs test.
2. Run full suites: `python -m unittest discover` (tests/ + ralphman/tests
   python tests) and `node ralphman/tests/run-all.js`; fix fallout
   (especially test_log_exporter / test_server / test_chat_engine which
   may assert on config keys or chat_fn signatures).
3. Update PROGRESS.md, commit with a message covering the review
   decisions (accepted/rejected values) from iteration 1.

**State:** all code changes for the three channels + UI are in the
workspace, uncommitted. No tests have been run yet this iteration — the
first task next iteration is running the suites and fixing fallout.

### Iteration 3 — test suites run; parity + CLI tests added

**Done this iteration:**
1. Ran the suites. `python -m unittest discover -s tests` (22 tests): OK.
   `node ralphman/tests/run-all.js`: 25 passed, 11/11 files. ralphman
   python suite (316 tests): exactly one failure —
   `test_settings.BuildRalphArgsTest.test_defaults_build_expected_flags`,
   which asserts the exact default flag list; updated it to include the
   six new flags (`--max-tokens 16384`, `--poll-interval 0.25`,
   `--kill-grace-timeout 5.0`, `--taskkill-timeout 10.0`,
   `--max-write-size 1000000`, `--max-edit-hunks 50`). Suite now passes
   (verified `tests.test_settings` in isolation: 43 tests OK).
2. Added `ChannelParityTest` to `ralphman/tests/test_settings.py`:
   an EXPECTED map (Settings field -> ralphman DEFAULTS key -> CLI flag
   -> env var) checked against `dataclasses.fields(Settings)`,
   `loop_settings.default_settings()`, and the `ralph/cli.py` source;
   plus a completeness test that EXPECTED covers every Settings field
   (with an EXEMPT set for model/base_url/api_key/duplicate ladder/retry
   knobs). Needed extra sys.path entries (workspace root +
   ralphman/migrations) to import `ralph2.settings` — same pattern as
   test_log_exporter.py.
3. Added `test_new_tool_settings_flow_through` to BuildRalphArgsTest
   (custom values for all six new keys).
4. Added `CliSettingsTests` to `tests/test_main.py`: defaults equal the
   hard-coded values, flag overrides, `RALPH_*` env-var overrides,
   out-of-range rejection (SystemExit) for all six flags, and a
   `ralph.main()` test asserting the six values are forwarded to
   `run_iteration` kwargs. All 7 tests in the module pass.

**Not yet done (next iteration, in order):**
1. Tool-level tests in `tools/test_tools.py`: `max_write_size` and
   `max_hunks` unit tests (WriteFileTests/EditFileTests) and registry
   dispatch tests that pass the new kwargs through `execute_tool`
   (e.g. small `max_write_size` rejected, `max_hunks=1` rejects a
   2-hunk edit). Optionally a `poll_interval` smoke test.
2. Chat-engine kwargs test in `ralphman/tests/test_chat_engine.py`:
   `run_chat_turn(..., max_tokens=..., max_write_size=...)` with a
   recording `chat_fn` (must accept `**kwargs`) and a write_file tool
   call that fails on the size cap.
3. Re-run the full suites: `python -m unittest discover -s tests`,
   ralphman python suite (`cd ralphman && python -m unittest discover
   -s tests`), `node ralphman/tests/run-all.js`.
4. Update PROGRESS.md, commit with a message covering the review
   decisions (accepted/rejected values) from iteration 1.

### Iteration 4 — final tests added; all suites green; committed

**Done this iteration:**
1. `tools/test_tools.py`: added `max_write_size` tests (default cap
   accepted, oversized content rejected with the exact error, invalid
   value rejected) to WriteFileTests; `max_hunks` tests (2 hunks with
   `max_hunks=1` rejected atomically, invalid value rejected) to
   EditFileTests; registry dispatch tests that pass `max_write_size=100`
   (write rejected, file not created) and `max_hunks=1` (edit rejected,
   file unchanged) through `execute_tool`, plus a `poll_interval=0.01`
   smoke test for run_command. 42 tests OK.
2. `ralphman/tests/test_chat_engine.py`: added
   `test_new_setting_kwargs_flow_to_chat_fn_and_tools` — a recording
   `chat_fn(**kwargs)` asserts `max_tokens=4096` reaches the model call,
   and a write_file tool call with `max_write_size=100` is rejected by
   the tool (error text stored in the tool message, file not created).
   20 tests OK.
3. Full suites re-run and green:
   - `python -m unittest discover -s tests`: 27 tests OK.
   - `cd ralphman && python -m unittest discover -s tests`: 320 tests OK.
   - `node ralphman/tests/run-all.js`: 25 passed, 11/11 files.
4. Committed with a message covering the review decisions (accepted:
   pollInterval, killGraceTimeout, taskkillTimeout, maxWriteSize,
   maxEditHunks, maxTokens; rejected: head/tail split ratio, read_file
   max line count, temperature, tool_choice).

**State:** goal complete; nothing outstanding.
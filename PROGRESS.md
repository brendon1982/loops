# Progress

## State

All acceptance criteria are implemented and verified, including the newest
one: filtering the events under Logs.

### 5. Filter events under logs (contains search)
* `ralphman/static/index.html`: added an `#event-filter` search input and an
  `#event-filter-count` span in the iteration detail's Events header.
* `ralphman/static/js/runs.js`:
  * `state.eventFilter` holds the trimmed, lower-cased needle.
  * `eventSearchText()` builds the searchable text (formatted event body plus
    event kind, step, tool name and command); `eventMatchesFilter()` does a
    case-insensitive contains check.
  * `renderEvents()` skips non-matching events, shows a
    `No events match "<needle>".` empty state and updates the match count.
  * `setEventFilter()` is wired to the input's `input` event (and Escape
    clears it); the filter resets when an iteration is opened.
* `ralphman/static/js/main.js`: passes `eventFilter` / `eventFilterCount`
  elements to the runs module.
* `ralphman/static/css/components.css`: `.events-header`, `#event-filter` and
  `.event-filter-count` styles.
* `ralphman/README.md`: documented the event filter.

### 1. Shutting down RalphMan stops any running feeder
* `ralphman/server.py`: `main()` now calls `shutdown_all()` in a `finally`
  block, which stops the feeder and any running loop on exit.

### 2. Stopping any running feeder stops any running loop
* `ralph_feeder.py`: the loop is started with `Popen` and its pid is written
  to `ralphman/loop.pid` (cleared when the loop exits).
* `ralphman/server.py`:
  * `feeder_stop()` also kills the pid in `loop.pid` (with `taskkill /T /F`
    on Windows) - including the case where the feeder already died and the
    loop was orphaned.
  * `/api/feeder/stop` now calls `stop_feeder_and_loop()`.
  * `/api/feeder/status` reports `loopRunning`.
  * Fixed `_pid_alive()` on Windows: `tasklist` output contains stray
    non-UTF-8 bytes, so it is now decoded with `errors="replace"` (it
    previously raised `UnicodeDecodeError`/returned `None` and reported
    every pid as dead).

### 3. Edit goal pane/card is full available height
* `ralphman/static/css/layout.css`: `.view` now uses `align-items: stretch`
  and `height: 100%`; `.view > .panel { height: 100% }` so the editor panel
  (and the goals list panel) fill the view.

### 4. Loop history card under logs takes full available height
* Same layout change as above, plus `ralphman/static/css/components.css`:
  `.item-list` now uses `min-height: 0` instead of `max-height: 60vh` so it
  flexes to fill the panel with its own scrollbar.

### Test fix
* `ralphman/tests/feeder.test.js`: the "clears the log output and resets the
  offset" test now awaits the async clear handler (the harness `click()` is
  fire-and-forget), fixing the previously failing test.

## Verification (this iteration)
* `node ralphman/tests/run-all.js` - **4/4 test files passed**, 17 tests in
  `runs.test.js` (6 new tests cover the filter: contains search,
  case-insensitivity, no-match empty state, clearing, reset on iteration
  change, and wiring through the input element).
* `python -m py_compile ralphman/server.py ralph_feeder.py` - OK.
* Live process checks on Windows:
  * `stop_loop()` kills a tracked child process tree.
  * `stop_feeder_and_loop()` kills both a fake feeder and its loop child.
  * `feeder_stop()` kills an orphaned loop when the feeder is already gone.
  * `_pid_alive()` correctly detects live and dead pids.

## Next

None - goal achieved.

## Iteration update: git-ignore `.ralph`
* New acceptance criterion: the `.ralph` folder should be git ignored.
* `.gitignore`: added `.ralph/`.
* `git rm -r --cached .ralph` - untracked the 71 previously committed
  `.ralph` files (working copy left intact).
* Verified: `git check-ignore -v .ralph` matches `.gitignore:5:.ralph/`,
  and `git status` no longer shows any `.ralph` entries.

## Loop breaker implementation

- `ralph.py`: duplicate detection keyed by tool name plus trimmed command and
  normalized result. The volatile `duration:` line is removed before
  comparison.
- 2nd identical result: execute and add a warning.
- 3rd: block before execution and append exactly one reflection user message
  after all tool results.
- 4th: end the iteration as `stuck`, then append `## Stuck` to `PROGRESS.md`.
- The same command stuck in two consecutive outer iterations exits 2 with
  `BLOCKED: repeated stuck pattern` and appends `## Blocked`.
- `README.md`: documented loop breaking; the output limit is now described in
  bytes.
- `test_ralph.py`: deterministic stubbed tests for warning, blocking, stuck
  state, reflection ordering, progress persistence, exit codes, and completion.

### Verification

- `python -m py_compile ralph.py test_ralph.py` - OK.
- `python -m unittest -v test_ralph.py` - 5/5 passed.
- Isolated live loop against `Qwen4-35B-A3B` - created and verified
  `hello.txt`, emitted `<promise>COMPLETE</promise>`, exit 0.

## Iteration update: 2.7 semantic duplicate detection (loop-breaker upgrade)

* New `tools/intent.py`: `intent_signature(name, arguments)` builds a
  `<kind>:<target>` signature for every tool type:
  * `read_file` -> `read:<path>`, `write_file` -> `write:<path>` (mode
    ignored), `edit_file` -> `edit:<path>`.
  * `run_command` -> shell parsing into read/write/append/test/commit/other
    plus the primary file/dir target (heredocs, redirections, `python -m`,
    `python -c` inline scripts, git subcommands, env prefixes); falls back to
    a normalised command prefix when unparseable.
* `ralph.py`: `command_key()` now returns the intent signature instead of
  tool name + exact command text; duplicate events and the blocked message
  carry the `intent` field; `stuck_key` is the signature, so the
  cross-iteration `BLOCKED: repeated stuck pattern` check also keys on intent.
* `tools/test_intent.py`: 13 tests, including the two runaway-run patterns
  (178 CSS appends and slice re-reads each collapse to one signature).
* `test_ralph.py`: new `ToolTypeDuplicateTests` base plus four subclasses -
  `read_file`, `write_file`, `edit_file`, `run_command` - each drives the full
  warn/block/stuck ladder with *varying* arguments that share one intent.
* `README.md`: loop-breaking section and file table updated.

### Verification

* `python -m unittest test_ralph tools.test_intent tools.test_tools` -
  56/56 passed.
* `python -m py_compile ralph.py tools/intent.py test_ralph.py` - OK.

## Next

None for this goal.

## Iteration update: tool-usage investigation (this iteration)

* Analyzed two RALF runs from `.ralph/` and documented findings in
  `investigations/run-analysis-20261207-193837-and-204303.md`:
  * `20261207-193837-406794` - efficient 24-step build of RalphMan; composite
    `run_command` calls dominate; heredoc chunking and truncation repair are
    the main costs.
  * `20261207-204303-327556` - runaway run: 178 near-identical "append one
    CSS rule" calls that the lexical loop breaker could not detect because
    each command text differed; run hit the step cap without completing.
* Cross-run findings and a first list of proposed tools are recorded in the
  same document.
* Note: the investigations folder was emptied by commit 4b764ed ("Remove
  markdown files from investigations folder"); this iteration recreates the
  findings there per GOAL.md.

## Iteration update: second run-pair analysis

* Analysed two more RALF runs and documented findings in
  `investigations/run-analysis-20261207-181619-and-212117.md`:
  * `20261207-181619-848154` - ideal 4-call bootstrap run (orient -> act ->
    record); every call is a composite that bundles verification.
  * `20261207-212117-451565` - investigation run: 13 near-duplicate
    "re-open the same JSONL, print one slice" calls; the lexical loop
    breaker finally fired on the 3rd *identical* script at step 27, but the
    12 textually-varied duplicates before it sailed through.
* Cross-pair findings (all four analysed runs) and the consolidated tool
  proposal list are recorded in the same document.

## Iteration update: final analysis written

* Wrote `investigations/final-analysis-and-proposed-tools.md`: consolidates
  the four analysed runs and proposes `read_file`, `write_file`,
  `edit_file`, `batch`, `workspace_status`, `run_tests`, plus an
  intent-signature upgrade to the loop breaker, with expected impact and an
  implementation order.
* All acceptance criteria met: the investigations folder contains the
  per-pair findings and the final analysis.

## Iteration update: tools 2.1-2.3 implemented in separate modules

* Implemented `2.1 read_file`, `2.2 write_file`, and `2.3 edit_file` from
  `investigations/final-analysis-and-proposed-tools.md`, and moved `run_command`
  out of `ralph.py` into its own module.
* New `tools/` package:
  * `tools/run_command.py` - shell detection, argv building, process-tree kill,
    and the `run_command` implementation (moved verbatim from `ralph.py`).
  * `tools/read_file.py` - `path`, optional `start_line`/`end_line` (1-based,
    inclusive), optional `max_bytes`; bounded output with an explicit
    truncation marker; workspace-escape protection.
  * `tools/write_file.py` - `path`, `content`, `mode` (`create` | `append`);
    creates parent directories; reports byte counts.
  * `tools/edit_file.py` - `path`, `edits` (list of `{find, replace}` hunks
    applied in order); each find must match exactly once; atomic (no partial
    writes on failure).
  * `tools/registry.py` - `TOOLS` spec list, `execute_tool()` dispatch, and
    `tool_metadata()` for structured duplicate-detection keys.
* `ralph.py` now imports `TOOLS`, `ToolOutcome`, `execute_tool`, and
  `tool_metadata` from `tools.registry`; the tool implementations and the
  shell helpers were removed from it. Duplicate detection now keys on the
  tool's structured command label (works for all four tools).
* `DEFAULT_PROMPT` and `PROMPT.md` updated to describe the four tools.
* `README.md` updated (files table, tool list).
* Unit tests: `tools/test_tools.py` - 31 tests covering `run_command`
  (exit codes, empty command, output truncation, timeout kill, argv),
  `read_file` (ranges, missing file, escape, byte cap), `write_file`
  (create/overwrite/append, parents, invalid mode, escape), `edit_file`
  (single/multi hunk, atomic failures, missing file), and the registry
  (dispatch for every tool, unknown tool, metadata).
* `test_ralph.py` updated: the duplicate-flow test now patches
  `ralph.execute_tool` instead of the removed `ralph.run_command`.

### Verification

* `python -m unittest test_ralph tools.test_tools` - 36/36 passed.
* `python -m py_compile ralph.py tools/*.py` - OK.
* End-to-end dispatch smoke test with a stubbed `chat`: write_file ->
  edit_file -> read_file -> COMPLETE, file content verified.

## Iteration update: --max-output flow-through audit

* Audited every tool file for max-output usage:
  * `tools/run_command.py` - already receives `max_output` from the CLI via
    `execute_tool()`; truncates command output at that limit. No change.
  * `tools/read_file.py` - had a hardcoded `DEFAULT_MAX_BYTES = 8000` that
    ignored the CLI value. Now accepts `default_max_bytes` (the caller's
    `max_output`); an explicit `max_bytes` argument still overrides it.
  * `tools/write_file.py` / `tools/edit_file.py` - return only short status
    strings (byte counts / hunk counts); no output cap applies. No change.
* `tools/registry.py`: `execute_tool()` now passes `default_max_bytes=max_output`
  to `read_file`.
* New tests in `tools/test_tools.py`: default-cap flow-through, explicit
  override, and a registry dispatch test proving `max_output=100` caps
  `read_file` output.

### Verification
* `python -m unittest tools.test_tools test_ralph` - 39/39 passed.
* `python -m py_compile tools/read_file.py tools/registry.py` - OK.

## Stuck

- Iteration: 1
- Identical results: 4
- Do not retry unchanged. Change approach or declare the blocker.

Command:

```text
edit_file
```

Last result:

```text
ok: applied 2 edit(s) to tools/intent.py
```

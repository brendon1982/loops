# Ralph loop

A minimal Ralph loop. Each outer iteration starts a fresh model conversation;
durable memory lives in `GOAL.md`, `PROGRESS.md`, and the workspace. The model
has five tools: `run_command` (non-interactive shell command), `read_file`,
`write_file`, `edit_file`, and `search_file` (pattern search with context
lines). Each tool is implemented in its own module under `tools/`.

Python 3.10+ is enough for the core loop. The Tree-sitter code tools
(`tools/code/`) require the dependencies in `requirements.txt`; see
[Dependencies](#dependencies) below.

## Dependencies

Run `pip install -r requirements.txt` before first use. The pinned
dependencies are:

* `tree-sitter` — the Tree-sitter parsing library used by the
  `code_*` tools (`code_outline`, `code_search_def`, and friends).
* `tree-sitter-python` — the Python grammar for those tools.
* `tree-sitter-javascript` — the JavaScript grammar for those tools.
* `tree-sitter-go` — the Go grammar for the Go language plugin.
* `tree-sitter-bash` — the Bash grammar for shell intent parsing.
* `tree-sitter-powershell` — the PowerShell grammar for shell intent parsing.

The launch scripts (`ralph.cmd` / `ralph.sh`) check that `tree_sitter`
can be imported and exit with a helpful message if it cannot.

## Quick start

1. Edit `GOAL.md` until "done" is concrete.
2. Check the endpoint:

   ```bash
   curl http://127.0.0.1:8080/v1/models
   ```

3. Run one iteration first:

   ```bash
   python -m ralph --max-iterations 1
   ```

4. Run the loop:

   ```bash
   python -m ralph
   ```

On Git Bash or Linux/macOS, `./ralph.sh` is equivalent. On Windows,
`ralph.cmd` is equivalent.

## What happens

Each iteration:

1. Loads `PROMPT.md`, `GOAL.md`, and `PROGRESS.md`.
2. Starts a new chat with the local OpenAI-compatible endpoint.
3. Gives the model the tools in `tools/` (`run_command`, `read_file`,
   `write_file`, `edit_file`, `search_file`).
4. Executes requested tool calls in this directory and returns their results.
5. Stops the iteration when the model stops calling tools.
6. Repeats with fresh context until `<promise>COMPLETE</promise>`,
   `<promise>BLOCKED</promise>`, or `--max-iterations`.

Per-iteration transcripts and the exact system prompt are written to
`.ralph/<timestamp>/`. That directory is git-ignored.

## Loop breaking

`ralph/duplicates.py` fingerprints each tool call by its **operation key** (see
`tools/intent.py`) and normalized result. The key depends on the tool type:

- `run_command` uses the **intent signature**: a parsed `<kind>:<target>`
  (kind is read/write/append/test/commit/other). Semantically identical
  commands with different text - e.g. repeated "append one CSS rule" commands
  touching the same file - collapse to one intent, so the ladder fires early.
- `read_file`, `write_file`, and `edit_file` use an exact key:
  `<tool>:<sha256 of the canonical JSON arguments>` (sorted keys, compact
  separators). Distinct operations - different line ranges, different content
  (even of equal length), or different edit hunks - get distinct keys, so
  legitimate work is never mistaken for a duplicate.
- `search_file` uses the intent signature `search:<path>:<pattern>`: the
  same pattern on the same path is the duplicate the ladder should catch;
  different patterns are genuinely different searches and never collapse.

The volatile `duration:` line is removed before comparison, so timing alone
cannot hide a duplicate. A changed result resets the count for that key.

Every tool call also carries a human-readable **label** naming the actual
target - the command for `run_command`, `read_file <path>` (with the line
range when supplied), `write_file <path> (mode=<mode>)`,
`edit_file <path> (<n> hunk(s))`, or `search_file <pattern>`. The label is what appears in console
output, the JSONL `command` field, the blocked-result `command:` line, the
reflection message, and the `## Stuck` section of `PROGRESS.md`, so the
feedback always names the real target. The JSONL events also record the
operation key as `intent` for diagnostics.

- 2nd identical result: the tool result gets a warning.
- 3rd: the command is blocked before execution; one user reflection message is
  appended after all tool results.
- 4th: the iteration ends as `stuck`, and a `## Stuck` section is appended to
  `PROGRESS.md`.
- If the same command is `stuck` in two consecutive outer iterations, the run
  exits `2` with `BLOCKED: repeated stuck pattern`.

The thresholds are `DUPLICATE_WARN_AT`, `DUPLICATE_BLOCK_AT`, and
`DUPLICATE_STOP_AT` in `ralph/constants.py`.

## Configuration

| Environment variable | Default | Meaning |
| --- | --- | --- |
| `RALPH_BASE_URL` | `http://127.0.0.1:8080/v1` | OpenAI-compatible API root |
| `RALPH_MODEL` | first `/v1/models` entry | Model id |
| `RALPH_API_KEY` | `OPENAI_API_KEY`, else empty | Bearer token |
| `RALPH_MAX_ITERATIONS` | `10` | Fresh-context iterations |
| `RALPH_MAX_STEPS` | `25` | Model/tool turns per iteration |
| `RALPH_COMMAND_TIMEOUT` | `120` | Seconds before a command is killed |
| `RALPH_MAX_OUTPUT` | `8000` | Output bytes returned to the model |
| `RALPH_INTERVAL` | `1` | Seconds between iterations |
| `RALPH_SHELL` | Git Bash on Windows, PowerShell, then cmd.exe; `bash`/`sh` elsewhere | Shell executable |

On Windows, the shell is auto-detected in this order: Git Bash, then
PowerShell (`pwsh` or `powershell` on `PATH`), then cmd.exe. `RALPH_SHELL`
overrides the choice.

Equivalent flags exist for most settings; see `python -m ralph --help`.

Example against this machine's endpoint:

```bash
RALPH_MODEL=Qwen4-35B-A3B python -m ralph --max-iterations 1
```

## Ralph feeder

`ralph_feeder.py` turns the loop into a goal queue. It watches the `goals/`
folder; whenever files are present it takes the alphabetically first file,
moves it into the root folder as `GOAL.md` (overwriting the previous goal),
and runs a Ralph loop. When the loop finishes successfully and more files
remain, it repeats until the `goals/` folder is empty, then waits for new
files. If a loop fails, the feeder stops so you can inspect the state.

### Usage

Start the feeder:

```bash
python ralph_feeder.py
```

On Windows, `ralph_feeder.cmd` is equivalent; on Git Bash or
Linux/macOS, `./ralph_feeder.sh` is equivalent.

### Multiple concurrent instances

The feeder can be pointed at any workspace so several loops can run side by
side (one feeder per workspace):

```bash
python ralph_feeder.py --workspace C:/path/to/workspace --instance alpha
```

* `--workspace <dir>` - the workspace root the loop runs in (the feeder
  passes `--workspace <dir>` through to `ralph.cmd`). Defaults to the
  directory containing `ralph_feeder.py`.
* `--goals <dir>` - the goals folder to monitor. Defaults to
  `<workspace>/goals`.
* `--instance <name>` - suffixes the singleton files so instances do not
  collide: `ralphman/data/loop-<name>.pid` and
  `ralphman/data/settings-<name>.json`. Without the flag the unsuffixed
  `loop.pid` / `settings.json` are used (inside `ralphman/data/`).

RalphMan can likewise manage a specific workspace:

```bash
cd ralphman
python server.py --port 8001 --root C:/path/to/workspace --instance alpha
```

`--root` selects the workspace (goals, `.ralph` history, `GOAL.md`,
`PROGRESS.md`) and `--instance` suffixes `feeder-<name>.log`, `feeder-<name>.pid`,
`loop-<name>.pid` and `settings-<name>.json` (all inside `ralphman/data/`). With no
flags the server manages its own parent directory with the unsuffixed file
names, so running one server per instance on different ports also works.

Queue goals by dropping files into `goals/`:

```bash
echo "# Goal\n\nAdd unit tests for ralph.py" > goals/01-tests.md
echo "# Goal\n\nRefactor the retry logic" > goals/02-retry.md
```

The feeder processes them in alphabetical order:

1. `goals/01-tests.md` is moved to `GOAL.md` and a loop runs to completion.
2. `goals/02-retry.md` is moved to `GOAL.md` (replacing the first goal) and
   a loop runs.
3. The `goals/` folder is empty, so the feeder idles until new files appear.

Notes:

* Name files with a numeric prefix (e.g. `01-`, `02-`) to control order.
* Each promoted file fully replaces `GOAL.md`; keep `PROGRESS.md` in mind,
  since it carries over between goals.
* The feeder stops with a non-zero exit code if a Ralph loop fails.

## RalphMan

RalphMan is a dependency-free web UI for managing Ralph, built on Python's
built-in `http.server` with plain HTML, CSS and JavaScript. From the browser
you can:

A side menu switches between six views:

* **Goals** - list, create, view, edit, rename and delete the files in
  the `goals/` folder.
* **Chat** - chat with the model; each chat is a SQLite database under
  `ralphman/data/chats/` and turns stream live over SSE.
* **Board** - a Kanban board (backlog, to-do, wip, done, failed) backed by
  SQLite (`ralphman/data/board.db` plus one goal database per card in
  `ralphman/data/goals/`), with an in-server scheduler that runs loops from
  the to-do column and moves cards to done/failed per the loop's exit
  status. Card details render the goal's events chat-style with live SSE.
* **Feeder** - start and stop the Ralph Feeder (`ralph_feeder.py`) and
  tail its output live in the browser.
* **Settings** - view and edit the loop settings stored in
  `ralphman/data/settings.json`.
* **Logs** - browse Ralph loop history from the `.ralph` folder: each run's
  config, per-iteration system prompts and the detailed JSON-L event logs,
  rendered chat-style with collapsible tool bubbles.

**SQLite is the source of truth; `.ralph/` is a derived archive.** The
board/scheduler loop engine (`ralphman/loop/`) writes events only to SQLite; a
log exporter mirrors them into the `.ralph/` tree so the Logs view keeps
working with real file dates.

The `ralph/` package, `ralph_feeder.py` and the `goals/` folder are the
frozen disaster-recovery path: deliberately untouched by the board/scheduler
stack, kept working for manual loop execution if the server-side stack ever
breaks.

### Launching

```bash
cd ralphman
python server.py            # serves http://127.0.0.1:8000
python server.py --port 9000
```

Or use the launchers: `ralphman.cmd` (Windows) or `./ralphman.sh`
(Git Bash / Linux / macOS). Then open http://127.0.0.1:8000 in a browser.

### Tests

`run_tests.py` runs every suite, times each one, and exits non-zero if any
fail, so it doubles as a pre-commit check:

```bash
python run_tests.py              # everything (Python + JS)
./run_tests.sh                   # same, Git Bash / Linux / macOS
run_tests.cmd                    # same, Windows
```

**Reading the verdict (agents: read this first).** Every run ends with
one or more unambiguous verdict lines — there is no need to grep for
`Ran N tests` / `OK` / `FAILED`, and **you must not re-run the suite to
double-check a result you can already see**:

```text
RESULT: PASS (65 python modules, 1417 tests, 0 failures)
RESULT: PASS
RESULT: PASS (js: PASS)
```

- Exit code `0` means everything that was selected passed; non-zero means
  at least one module/suite failed (failed modules are listed, with their
  full captured output printed before the summary table).
- The summary table shows per-module PASS/FAIL with test counts and a
  `total` row; the `RESULT:` lines are the authoritative verdict.
- On a green run the per-module unittest output is captured, not echoed,
  so `Ran N tests` / `OK` lines do not appear — that is expected, not a
  missing summary. The counts are in the summary table instead.

**Failure logs (agents: read this before re-running anything).** Every
failing run — full or scoped (`-k`/filter) — writes its captured output to
`.failed-test-runs/<UTC-timestamp>/` at the repo root (git-ignored, created
on demand). Run folders older than 24 hours are deleted automatically at
the start of each run — read the log right after the failure, not later:

```text
.failed-test-runs/20260612T143000Z/
  tests_test_board_api_cards.log   <- one file per failed module
  js.log                           <- JS suite output, when it ran
  summary.txt                      <- verdict block + summary table
```

The verdict block also prints the log folder path and a ready-made
re-run command. **Do not re-run the whole suite to see what failed** —
read the log file, then re-run just the failed module(s):

```bash
python run_tests_parallel.py -k <failed-module-label>
```

This also makes flaky tests diagnosable: compare the log from the failing
run with a later run to see whether the failure reproduces.

What to run, by intent:

```bash
python run_tests.py              # full suite: Python + JS (pre-commit check)
python run_tests.py --python-only  # Python modules only, no JS
python run_tests.py js           # JS client tests only
python run_tests.py ralphman     # only suites/modules whose name matches
python run_tests.py ralphman loop  # several areas at once
python run_tests.py --list       # show the suite names
python run_tests.py -v           # verbose unittest output
```

A filter that matches no Python modules (e.g. `js`) automatically falls
back to the sequential path, whose suite names include `js`, so the
obvious invocation always does what it says.

For a faster full run, `run_tests_parallel.py` shards every Python test
module across worker processes instead of running whole suites
sequentially:

```bash
python run_tests_parallel.py     # everything, one worker per CPU core
python run_tests_parallel.py -j 4  # exactly 4 workers
python run_tests_parallel.py --js   # also run the JS suite afterwards
```

Useful flags:

```bash
python run_tests_parallel.py --list   # show the discovered module list
python run_tests_parallel.py -k board # only modules whose label matches (repeatable)
python run_tests_parallel.py -j 8     # 8 worker processes (default: os.cpu_count())
```

Each module runs in its own subprocess with its output captured, so
failures are reported per module (full output printed first, then a
per-module PASS/FAIL summary table with test counts and wall time, then
the `RESULT:` verdict lines described above). The script exits non-zero
if any module fails, so it works as a pre-commit check too.

Reach for the parallel runner for the full suite / pre-commit on
multi-core machines; use the sequential `run_tests.py` when debugging a
single failing module or when interleaved live output matters.

The suites are:

| Suite | What it runs |
| --- | --- |
| `tests` | Loop-program tests, discovered from the repository root |
| `feeder` | `test_ralph_feeder.py` |
| `tools` | `tools/test_tools.py` and `tools/test_intent.py` |
| `ralphman` | Web UI server tests, discovered from inside `ralphman/` |
| `loop` | Board/scheduler loop tests in `ralphman/loop/tests/`, discovered from the repository root |
| `js` | Client behaviour tests via `node ralphman/tests/run-all.js`; skipped automatically when `node` is not on PATH |

The Python suites are `unittest`-based; `pytest` is not required and is not
installed. Note that `ralphman/` is not an importable package, so its suite
must be discovered from inside that directory — `run_tests.py` handles this
for you.

The parallel runner does not use the suite grouping above: it discovers
every Python test module individually (including `shared/tests/`, which
the sequential runner does not cover) and reports results per module
rather than per suite.

The client code has behavior-based tests with a small DSL test harness
(fake DOM, fake fetch). Run them on their own with:

```bash
node ralphman/tests/run-all.js
```

Each test file prints `N passed, M failed`; the run ends with
`RESULT: PASS` or `RESULT: FAIL` and exits non-zero on any failure.

### Code analysis

`dup_lint.py` fingerprints every Python and JavaScript file in the repo
for duplicated code, using two deterministic passes per language: a
tree-sitter concrete-syntax-tree skeleton hash (structural clones) and
a coarser second pass — a stdlib `ast` normalized dump for Python,
a coarse CST shape hash for JavaScript (no stdlib AST exists for JS).
Functions whose fingerprints match are reported as duplicate groups
with file and line ranges. Vendored/minified third-party code is
skipped.

```bash
python dup_lint.py              # scan the repo, write findings
python dup_lint.py --json       # print the summary to stdout
python dup_lint.py --out DIR    # choose the output directory
```

Output lands in `.dup-lint/` at the repo root (gitignored; created on
demand): `summary.json` (stats plus the top groups — read this first),
`findings.jsonl` (one JSON object per duplicate group, ordered by
size), and `SUMMARY.md` (human-readable). Both JSON files carry a
`schema_version` field, and output is deterministic: the same code
always produces the same hashes and ordering.

**For agents:** run the script, read `summary.json` to get oriented,
then drill into `findings.jsonl` for the groups you want to judge.
Findings are candidates, not conclusions — similar fingerprints can be
coincidence; verify before proposing refactors. The script exits 0 by
default (findings are data, not failure); `--fail-on-findings` flips
that for CI-style use.

The client code is split into small modules under `ralphman/static/js/`
(`api.js`, `nav.js`, `goals.js`, `chat.js`, `board.js`, `feeder.js`,
`runs.js`, `events.js`, `main.js`) and stylesheets under
`ralphman/static/css/` (`base.css`, `layout.css`, `chat.css`, `board.css`,
`runs.css`, and friends).

## Files

| File | Purpose |
| --- | --- |
| `ralph/` | The v1 loop package (`api`, `cli`, `context`, `duplicates`, `iteration`, `main`, `normalization`, `progress_notes`, `prompts`). **Frozen disaster-recovery island**: self-contained, referenced by nothing, and its few remaining `tools/` imports are documented exceptions (see below). Future changes go to `ralphman/loop/` |
| `ralphman/loop/` | The v2 board/scheduler loop engine (a loop-concerns-only package under RalphMan): emits events to a sink (SQLite in production), reuses `tools/` and the duplicate-detection ladder from `ralph/` |
| `tools/` | Tool implementations: `run_command.py`, `read_file.py`, `write_file.py`, `edit_file.py`, `search_file.py`, `loop_registry.py`, `loop_registry_v2.py`, `chat_registry.py`, `intent.py` |
| `tools/test_tools.py` | Unit tests for all tools |
| `PROMPT.md` | System prompt; edit for project-specific rules |
| `GOAL.md` | The objective and acceptance criteria |
| `PROGRESS.md` | Durable notes between iterations |
| `tests/` | Loop-program tests, split by concern: duplicate flow, duplicate tools, progress phase, progress notes, `main`, normalisation, network guard |
| `tools/intent.py` | Intent signatures for semantic duplicate detection |
| `tools/test_intent.py` | Intent-signature unit tests |
| `run_tests.py` | Test runner: runs every Python and JS suite, times each, exits non-zero on failure. Launchers: `run_tests.cmd`, `./run_tests.sh` |
| `dup_lint.py` | Duplication linter (tree-sitter CST + stdlib AST passes for Python, CST shape pass for JS); language handlers in `dup_lint_langs.py`; writes gitignored findings to `.dup-lint/` |
| `ralph_feeder.py` | Goal-queue feeder; runs loops from `goals/`. Frozen disaster-recovery path |
| `goals/` | Drop goal files here for the feeder |
| `ralphman/` | Web UI: goals, chat, board + scheduler, feeder, settings, logs |
| `.ralph/` | Transcripts, generated per run; a derived archive mirrored from the goal databases by the log exporter |

## The v1 freeze

`ralph/` is the **frozen disaster-recovery loop**. It exists so a working
loop survives even if everything else breaks: nothing outside `ralph/`
and `tests/` (its own test suite) may import it, and it imports nothing
from `shared/`, `ralphman/`, or the v2 loop package.

The isolation is enforced by `tests/test_v1_island.py`, which scans the
workspace for inbound and outbound imports of the `ralph` package.

**Documented exception:** `ralph/` still imports `tools.loop_registry`,
`tools.edit_file`, `tools.run_command`, `tools.write_file`, and
`tools.intent` in 8 places. These imports were introduced by commit
`61d6a29` ("Split tools registry...") *before* the freeze, and the
freeze rule is *never edit `ralph/` to pass the guard test* — so they
are grandfathered in the guard test instead of being removed. Any new
outbound import inside `ralph/` fails the test.

**Do not modify `ralph/`.** All future loop development happens in
`ralphman/loop/`. If the guard test ever fails, fix the other side of
the import or document a new exception — never edit v1.

## Safety

This is not a sandbox. The model can run any shell command your user can run,
including commands that read or modify files outside this directory. Review
`GOAL.md` before starting, keep backups or use git, and do not put secrets in
the workspace. The loop never pushes to a remote by itself.

If a command times out, its process tree is killed. Each request retries
transient `429`/`5xx` responses up to four times.

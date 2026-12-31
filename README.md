# Ralph

A web-driven coding agent system. Work is captured as **goal cards on a
Kanban board**; an in-server scheduler pulls the lowest-position to-do
card and runs the **loop engine** (`src/ralphman/loop/`) against it, card by
card. Each outer iteration starts a fresh model conversation; durable
memory lives in the goal database (goal text, events, progress record)
and the workspace itself (including `PROGRESS.md` in the workspace and
`AGENTS.md` project conventions, which are injected as prompt guidance).

The model gets a focused tool set: `run_command` (non-interactive shell
command), `read_file`, `write_file`, `edit_file`, `search_file` (pattern
search with context lines), Tree-sitter `code_*` tools, board/goal
helpers, and `progress_update` (the durable progress record). Each tool
is implemented under `tools/` and offered to the loop through
`tools/feature_board/loop_registry_v2.py`.

Python 3.10+ is enough for the core loop. The Tree-sitter code tools
(`tools/code/`) require the dependencies declared in `pyproject.toml`;
see [Dependencies](#dependencies) below.

## Dependencies

`pyproject.toml` is the single source of truth for dependencies, split
like `package.json` dependencies vs devDependencies:

- **Runtime** — `pip install .` before first use. These are:



* `tree-sitter` — the Tree-sitter parsing library used by the
  `code_*` tools (`code_outline`, `code_search_def`, and friends).
* `tree-sitter-python` — the Python grammar for those tools.
* `tree-sitter-javascript` — the JavaScript grammar for those tools.
* `tree-sitter-go` — the Go grammar for the Go language plugin.
* `tree-sitter-bash` — the Bash grammar for shell intent parsing.
  * `tree-sitter` — the Tree-sitter parsing library used by the
    `code_*` tools (`code_outline`, `code_search_def`, and friends).
  * `tree-sitter-python` — the Python grammar for those tools.
  * `tree-sitter-javascript` — the JavaScript grammar for those tools.
  * `tree-sitter-go` — the Go grammar for the Go language plugin.
  * `tree-sitter-bash` — the Bash grammar for shell intent parsing.
  * `tree-sitter-powershell` — the PowerShell grammar for shell intent parsing.
- **Dev tooling** (linters, type checker, test tooling: ruff, semgrep,
  mypy, pytest) — `pip install ".[dev]"` in addition to the runtime
  deps. Needed only for development (`python run_tests.py` runs the
  ruff/semgrep gates); the server itself needs none of them.

A thin `requirements.txt` is kept for compatibility and contains only
the runtime pins; `pyproject.toml` remains authoritative if the two
ever drift.

## Quick start

1. Check the endpoint (or any OpenAI-compatible / Anthropic endpoint —
   see [API providers](docs/api-providers.md)):

   ```bash
   curl http://127.0.0.1:8080/v1/models
   ```

2. Start the server:

   ```bash
   python src/ralphman/server.py            # serves http://127.0.0.1:8000
   ```

3. Open http://127.0.0.1:8000 in a browser.

4. Create goal cards on the board (a good card matters — see
   [docs/writing-goals.md](docs/writing-goals.md)) and start the
   scheduler. The scheduler pulls the lowest-position to-do card, runs
   the loop, and moves the card to done/failed per the loop's exit
   status.

## What happens

When the scheduler picks up a card, each iteration:

1. Builds the system prompt (`src/ralphman/loop/context.py`): the base
   prompt from `src/ralphman/shared/prompts.py`, the workspace guidance files
   (e.g. `AGENTS.md`, via `src/ralphman/shared/prompt_files.py`), and the card's
   goal text plus the progress record from the goal database.
2. Starts a new conversation with the configured model endpoint.
3. Gives the model the tools from `tools/feature_board/loop_registry_v2.py`.
4. Executes requested tool calls in the workspace and returns their
   results.
5. Stops the iteration when the model stops calling tools.
6. Repeats with fresh context until the loop's completion promise, its
   blocked promise, or `maxIterations`.

Per-iteration transcripts and the exact system prompt are written to
`.ralph/<run-id>/` by the log exporter. That directory is git-ignored.

## Loop breaking

There is no duplicate-detection ladder: the engine never fingerprints
tool calls or blocks repeated commands. A run ends on one of these
signals (see `src/ralphman/loop/engine.py` and `src/ralphman/loop/steps.py`):

- **Complete promise** - the model emits `<promise>COMPLETE</promise>`
  in a normal or forced progress phase; the run ends `complete` and the
  card moves to done.
- **Blocked promise** - the model emits `<promise>BLOCKED</promise>`;
  the run ends failed with the reason in the progress record.
- **Step limit** - an iteration that exhausts `maxSteps` without a
  promise marker emits `step_limit` and the next iteration starts fresh.
- **Max iterations** - `maxIterations` fresh-context iterations without
  a completion ends the run failed.
- **Cancel** - a stop request ends the run `stopped` mid-iteration or
  during the inter-iteration interval.

Context exhaustion is handled separately: a context-recovery ladder
(`src/ralphman/loop/context_recovery.py`) tries to shrink the conversation;
when no request can be sent without crossing the window, the run ends
failed with `context_exhausted`.

## Configuration

Loop settings live in `src/ralphman/data/settings.json` and are edited in the
Settings view. Key fields (defaults in `src/ralphman/settings/defaults.py`):

| Setting | Default | Meaning |
| --- | --- | --- |
| `baseUrl` | `http://127.0.0.1:8080/v1` | OpenAI-compatible API root |
| `model` | first `/v1/models` entry | Model id |
| `provider` | `openai` | API dialect (`openai` or `anthropic`) |
| `apiKey` | empty | Bearer token |
| `maxIterations` | `10` | Fresh-context iterations |
| `maxSteps` | `25` | Model/tool turns per iteration |
| `commandTimeout` | `120` | Seconds before a command is killed |
| `maxOutput` | `8000` | Output bytes returned to the model |
| `interval` | `1` | Seconds between iterations |
| `promptFiles` | `["AGENTS.md"]` | Workspace files injected as prompt guidance |

Changes made while a loop is running apply to the *next* loop: the engine
re-reads the settings when it starts.

## RalphMan

RalphMan is a dependency-free web UI for managing Ralph, built on Python's
built-in `http.server` with plain HTML, CSS and JavaScript. A side menu
switches between six views:

* **Chat** - chat with the model; each chat is a SQLite database under
  `src/ralphman/data/chats/` and turns stream live over SSE.
* **Board** - a Kanban board (backlog, to-do, wip, done, failed) backed by
  SQLite (`src/ralphman/data/board.db` plus one goal database per card in
  `src/ralphman/data/goals/`), with features grouping cards and tracking
  them through their lifecycle (draft, running, complete).
  The scheduler runs loops from the to-do column and moves cards to
  done/failed per the loop's exit status. Card details render the goal's
  events chat-style with live SSE.
* **Settings** - view and edit the loop settings stored in
  `src/ralphman/data/settings.json`.
* **Logs** - browse loop history from the `.ralph` folder: each run's
  config, per-iteration system prompts and the detailed JSON-L event logs,
  rendered chat-style with collapsible tool bubbles.
* **Events** - inspect the durable event queue (and its dead-letter
  entries).
* **Health** - liveness reports for the server's background services
  (see [docs/health.md](docs/health.md)).

**SQLite is the source of truth; `.ralph/` is a derived archive.** The
loop engine writes events only to SQLite; a log exporter mirrors them
into the `.ralph/` tree so the Logs view keeps working with real file
dates.

See [src/ralphman/README.md](src/ralphman/README.md) for the full API
surface and layout.

### Launching

```bash
python src/ralphman/server.py            # serves http://127.0.0.1:8000
python src/ralphman/server.py --port 9000
```

Then open http://127.0.0.1:8000 in a browser.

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
| `tests` | Repository-root tests (browser, code tools, guardrails, dup-lint), discovered from the repository root |
| `tools` | The `tools/` package's own test modules (family-package suites plus `tools/tests/`), discovered from the repository root |
| `ralphman` | Web UI server tests (`src/ralphman/tests/`, area subfolders), discovered from the repository root |
| `loop` | Loop engine tests in `src/ralphman/loop/tests/`, discovered from the repository root |
| `js` | Client behaviour tests via `node src/ralphman/tests/run-all.js`; skipped automatically when `node` is not on PATH |

The Python suites are `unittest`-based; `pytest` is not required and is not
installed. `src/ralphman/tests/` is deliberately not a package: its modules run
per-file (`unittest discover -s <dir> -t <dir> -p <file>`) from the
repository root — `run_tests.py` handles this for you.

The parallel runner does not use the suite grouping above: it discovers
every Python test module individually (including `src/ralphman/shared/tests/`, which
the sequential runner does not cover) and reports results per module
rather than per suite.

**Python test profiling.** The `investigations/python-profiling/`
folder holds ad-hoc, read-only profiling tools for the Python test
suite: a whole-suite `cProfile` harness (`profile_tests.py`),
wall-clock-per-test measurement (`per_test_driver.py` / single-module
runner `per_test_single.py`), per-module wall timers
(`time_ralphman_modules.py`, `time_tools_modules.py`), and pstats
analysis scripts (`profile_top.py`, `profile_aggregate.py`, and
friends). See `investigations/python-profiling/README.md` for what
each one does and how to invoke them.

The client code has behavior-based tests with a small DSL test harness
(fake DOM, fake fetch). Run them on their own with:

```bash
node src/ralphman/tests/run-all.js
```

Each test file prints `N passed, M failed`; the run ends with
`RESULT: PASS` or `RESULT: FAIL` and exits non-zero on any failure.

### Code analysis

`dup_lint.py` fingerprints every Python and JavaScript file in the repo
for duplicated code, using two deterministic passes per language: a
tree-sitter concrete-syntax-tree skeleton hash (structural clones) and a
coarser second pass — a stdlib `ast` normalized dump for Python, a
coarse CST shape hash for JavaScript (no stdlib AST exists for JS).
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

The client code is split into small modules under `src/ralphman/static/js/`
(`api.js`, `nav.js`, `chat.js`, `board.js`, `settings.js`, `runs.js`,
`events.js`, `main.js`, and friends) and stylesheets under
`src/ralphman/static/css/` (`base.css`, `layout.css`, `chat.css`, `board.css`,
`runs.css`, and friends).

## Documentation

Cross-cutting design documents live in `docs/`:

* [docs/board-flow.md](docs/board-flow.md) — how work moves through the
  board: scheduler and coordinator.
* [docs/writing-goals.md](docs/writing-goals.md) — how to write a good
  goal card (the formula, anti-patterns, reference example).
* [docs/api-providers.md](docs/api-providers.md) — the model client
  layer: OpenAI-compatible and Anthropic dialects, routing, and how to
  add a provider.
* [docs/health.md](docs/health.md) — the health bus: how background
  services report liveness.
* [docs/chat-attachments.md](docs/chat-attachments.md) — how image
  attachments flow from the chat composer to the model.
* [docs/clock-seam.md](docs/clock-seam.md) — the injectable clock seam:
  `Clock`/`RealClock`/`FakeClock`, which production sites use it, the
  no-direct-`time.sleep` guardrail, and the measured runtime win.

## Files

| File | Purpose |
| --- | --- |
| `src/ralphman/` | The web UI server (src-layout package tree): board + scheduler + coordinator, loop engine, chat, settings, events, health, logs |
| `src/ralphman/loop/` | The loop engine: prompt builder, iteration steps, progress store/notes, event sinks, per-card settings |
| `src/ralphman/shared/` | Cross-consumer shared layer (folded into the package tree; still imported as the flat ``shared`` name): API clients and routing, prompt text, constants, normalization, token usage |
| `tools/` | Tool implementations organized into family packages — `file_tools/` (file/shell surface), `code_tools/` (Tree-sitter surface), `feature_board/` (board/goal/feature tools and `loop_registry_v2.py`), `chat_support/` (chat-scoped tools and `chat_registry.py`) — plus cross-cutting glue in `support/` (`tools_helpers.py`, `db_template.py`, `browser_tools.py`, ...), the cross-tool plumbing (`sqlite_conn.py`), the tool test tree (`tests/`), and repo tooling (`semgrep_run.py`) |
| `tests/` | Repository-root test modules, subfolderized by area: `browser/`, `code_tools/`, `guardrails/` (incl. the network-guard re-export and dup-lint/file-size guardrails) |
| `src/ralphman/shared/tests/` | Tests for the shared layer, subfolderized into `clients/` (API clients) and `context/` (context/prompt utilities) |
| `docs/` | Cross-cutting design documentation |
| `run_tests.py` | Test runner: runs every Python and JS suite, times each, exits non-zero on failure. Launchers: `run_tests.cmd`, `./run_tests.sh` |
| `run_tests_parallel.py` | Parallel test runner: shards every Python test module across worker processes |
| `dup_lint.py` | Duplication linter (tree-sitter CST + stdlib AST passes for Python, CST shape pass for JS); language handlers in `dup_lint_langs.py`; writes gitignored findings to `.dup-lint/` |
| `src/ralphman/data/` | All runtime data (settings, board, chats, per-card goal databases) — created automatically, gitignored |
| `.ralph/` | Transcripts, generated per run; a derived archive mirrored from the goal databases by the log exporter |

## Safety

This is not a sandbox. The model can run any shell command your user can run,
including commands that read or modify files outside this directory. Review
the goal card before starting, keep backups or use git, and do not put secrets
in the workspace. The loop never pushes to a remote by itself.

If a command times out, its process tree is killed. Each request retries
transient `429`/`5xx` responses up to four times.
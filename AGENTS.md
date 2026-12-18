# AGENTS.md — Project Conventions

Standing guidance for any agent working in this repository. This file
complements the base system prompt (tool usage, work loop, promise
markers); it does not repeat it. Follow these conventions in every task.

## File size limit

- No new Python file may exceed **500 lines**.
- When you must edit a Python file that is already over 500 lines, prefer
  splitting it as part of the change if the goal allows (e.g. extract a
  cohesive module, package, or mixin).
- A grandfathered allowlist exists for legacy files that are temporarily
  exempt; an enforcement test checks new files against
  the limit and the allowlist. Do not add new entries to the allowlist.
- The size limit is enforced by `tests/test_file_size_guardrail.py`, which
  fails the suite if any Python file exceeds 500 lines unless it is in the
  allowlist. The allowlist only shrinks: remove entries as the
  corresponding split goals land.
- When splitting, keep it mechanical: move code without changing behavior
  (see pure-refactor discipline below).

### When a file is over the limit

The size limit is never a license to reduce coverage or contort code.
The only acceptable moves are:

1. **Trim comments/docstrings** — remove redundancy, not information.
2. **Split the file mechanically by area** — move cohesive groups into
   sibling modules (the repo's precedent: `test_chat_engine.py` was
   split into per-area test modules sharing `chat_engine_helpers.py`).
3. **Move code/tests to a module where they cohesively belong** — the
   justification must be cohesion, not line count.

What is **not** acceptable:

- **Never delete tests to reduce line count.**
- **Never merge a test's assertions into an unrelated test** to save
  lines — that hides the deletion and buries coverage in the wrong
  module.
- Landing "exactly at the limit" is a smell: it means you were
  optimizing for the metric, not the structure. Prefer a real split
  over squeezing.

## No goal/file numbers in comments

- Do not reference goal numbers, file numbers, or other ephemeral
  work-item identifiers in code comments or docstrings. Describe the
  change or the behavior instead ("extracted from the server monolith"
  not "refactor for work item 11").
- Historical provenance that carries meaning must be expressed without
  a number: describe *what* happened and *why it matters*, not which
  work item produced it.
- This convention applies to new code. It is enforced repo-wide by
  the semgrep rule `.semgrep/rules/no-goal-numbers-in-comments.yml`
  (with fixture tests) in the test-runner gate, in addition to the
  guardrail test.

## Comments stay in sync with code

- When you change behavior or an invariant, update the comments that
  describe it **in the same commit**. A comment that states a reason
  ("there is no X event, so we poll") must be re-checked whenever that
  reason stops being true — a stale rationale reads as an authoritative
  invariant and misleads the next reader (including an AI agent).
- Prefer comments that state the **current** invariant over comments
  that narrate history or justify a workaround that no longer applies.
  Delete a stale rationale rather than leaving it as archaeology.
- Keep in-code comments short; anything longer belongs in `docs/`
  (see the Documentation section below).

## Pure-refactor discipline

When a goal says "pure refactor", all of the following must hold:

- **No behavior changes** — the code must do exactly what it did before.
- **No API changes** — public names, signatures, and module paths stay
  intact; re-export moved symbols if needed so existing imports keep
  working.
- **Test count unchanged** — no tests added, removed, skipped, or
  deleted; the same tests run before and after.
- **All existing tests must pass** — a failing test means the refactor
  changed behavior; fix the refactor, not the test.
- Verify with the full test suite before completing, not just the tests
  you expect to be affected.

## Test discipline

The canonical entry points are `run_tests.py` (default: parallel via
`run_tests_parallel.py`) and `run_tests_parallel.py` directly. Every rule
in this section applies regardless of which one you invoke.

- Run the **narrowest useful test first** (the specific test file or test
  covering your change) to get fast feedback.
- Run the **full suite before completing** the goal; a narrow test
  passing is not sufficient evidence on its own. Run it through the
  repo's parallel runner — `python run_tests.py` (~30s wall including
  the client-side JS suite) — never raw `python -m pytest` for the full
  suite. Raw pytest is sequential (~2.5 minutes), exceeds the tool
  timeout, and runs modules in-process, defeating the runner's
  per-module isolation; it also never runs the JS client suite at all.
  Raw pytest is acceptable only for a single narrow module during
  diagnosis (e.g. `python -m pytest tests/test_foo.py`). The JS suite
  runs via node automatically and is skipped on machines without node;
  do not pass `--python-only` unless you are deliberately isolating a
  Python-only regression.
- **Never weaken an assertion to make a test pass** — never delete,
  skip, loosen, or rewrite a test's expectations just to get green. If a
  test fails, diagnose whether the code or the test is wrong and fix
  accordingly.
- **Never delete a test — or fold its assertions into an unrelated
  test — to bring a file under the size limit.** A test may only be
  removed when its scenario *and every assertion* are provably covered
  by a named surviving test, cited in the commit message. "Duplicate
  coverage" without naming the surviving test and showing the assertion
  there is not an acceptable justification. Moving a test between
  modules requires a cohesion justification, not a line-count one.
- **No test may read or write the real `ralphman/data/` directory**
  (`chats.db`, `board.db`, `settings.json`, pid/log files). A test that
  leaks into it interferes with the running server (SQLite I/O errors on
  the shared database files, consumer threads killed, events silently
  lost).
- **Every test base that can trigger a publish must set the default
  event log on *every* `events_log` module object production code can
  bind** — the top-level `events_log`, the package-qualified
  `ralphman.events_log` twin, and any other alias. They are distinct
  module objects with separate `_default_log` globals; see
  `coordinator_helpers.py` for the pattern.
- **A loop goal that serves a page for visual QA must isolate its
  data dir** — never boot the full `server.py` with default flags (that
  opens the live board/chat/goal databases and can corrupt or fail to
  boot against the live instance). Use `--data-dir <temp dir>`,
  `--instance <name>`, or a plain static file server, and kill any
  background server you spawn before completing the goal. See
  `docs/data-dir-ownership.md`.
- **Use the `paths_snapshot` helper** (`snapshot_paths` /
  `restore_paths`, or `PathsSnapshotMixin`) and the `journal_mode="OFF"`
  test seam; never call a bare `paths.configure()` without sandboxing
  `APP_DIR` to a temp dir first.
- **Always run through the parallel runner; because it isolates test
  modules into separate processes**, a single-module tripwire cannot
  catch cross-module leaks — the discipline must live in each test
  base, not in one guard module.
- **Test bases that construct production services (consumers, watchdogs,
  coordinators, schedulers) must inject fakes at every external
  boundary** — model calls (`classify_fn` / `chat_fn` / `chat=` /
  `agent_runner=`), HTTP, and the filesystem. A service built with its
  production defaults is one stray event row or one lazily-resolved
  `paths` lookup away from a real API call or a real `ralphman/data/`
  read; "nothing triggers it today" is not isolation. When a service
  has no seam for a boundary, add one rather than relying on the
  default never firing.
- **Tests that assert on time-dependent production output must use the
  clock seam** — obtain time through the injectable clock
  (`shared/clock.py`; `FakeClock` from `shared/testing.py`) rather than
  real wall-clock reads. Do not patch `time` globally and do not assert
  on real wall-clock values; see `docs/clock-seam.md` for the protocol
  and `FakeClock` usage.
- **Every test module that can reach the network must install a
  fail-fast network guard** (the `tests/network_guard.py` pattern:
  block `socket.create_connection` in `setUpModule`, restore it in
  `tearDownModule`). A missed mock should fail the test immediately,
  not hang until the harness timeout or silently hit the configured
  API. Per-module installation is required — see the parallel-runner
  rule above — but the guard itself is shared, not reimplemented.

## Static analysis (ruff and semgrep)

- `ruff check .` runs as a gate inside the test runner, before any test
  module: findings fail the suite verdict and the exit code. Fix the
  code, not the config, unless the config itself is wrong.
- `--no-ruff` skips the gate (diagnosis only). Do not use it to make a
  run green; the gate exists so conventions are mechanically enforced,
  not just documented here.
- The rule set lives in `ruff.toml`. Every ignore there carries a
  comment explaining why; read it before adding or removing an ignore.
  The philosophy: enable only rules where every finding is a real bug
  or a mechanical fix. Do not enable opinionated rewrite rules
  (SIM, PTH, ARG, D) — they invite churn on working code.
- **Never run a blanket `ruff check --fix .`.** Two rule classes are
  unsafe in this repo and their auto-fixes break the suite:
  - **I001 (import sorting) is disabled on purpose.** Test modules
    mangle `sys.path` *between* import blocks; ruff's fixer moves
    imports across those inserts and breaks the runs (verified).
    Import order here is load-bearing — treat it as a human convention.
  - **F401/F811 (unused imports) are disabled on purpose.** Many
    imports exist purely for re-export so existing `from x import y`
    call sites keep working; removing them breaks imports at runtime.
    Review them by hand, never by sweep.
- **C901 (complexity) is set to 60 as a deliberate ratchet**, not an
  accident: the pre-gate baseline has three functions over the target
  of 15 (59, 52, 31). The gate blocks any *new* function over 60 or
  growth past 60. Lower the threshold toward 15 only alongside real
  function splits of those three — never by editing the call sites to
  look simpler.

Semgrep runs in the same gate position, immediately after ruff:

- **Convention rules live in `.semgrep/rules/`** with their rationale
  in each rule's `message`. Three conventions are mechanically
  enforced there instead of only in prose below:
  - raw `sqlite3.connect` in feature code (`no-raw-sqlite-connect`),
  - goal/file numbers in comments (`no-goal-numbers-in-comments`),
  - `icon()` output as a direct `h()` child (`icon-not-direct-h-child`).
- **Rule-fixture tests (`.semgrep/tests/`) run before the repo scan**,
  so a rule that stops matching fails loudly instead of passing
  silently. Every new rule needs fixtures (one bad, one good).
- **Suppressions use a trailing `# nosemgrep: <rule-id>` comment on
  the finding line, with a rationale.** Leading comment blocks do
  not suppress in semgrep; verified against 1.189. Only sanctioned
  seams and deliberate test proofs get a marker — never to silence a
  real violation.
- The wrapper is `tools/semgrep_run.py` (semgrep removed its
  `python -m semgrep` entry point in 1.38 and the console script is
  not on PATH). A new mechanically-checkable convention belongs in a
  rule with fixtures, not only in this file — prose is forgotten
  mid-context; a failing rule is not.

## Database connections and migrations

- **Never bypass the store's connection machinery.** Every read or
  write against a store database must go through the store's own
  connect path (e.g. `ChatStore._connect_chat` / `_catalogue`), which
  runs the schema migrations lazily on first connect. Raw
  `sqlite3.connect(...)` calls in feature code — especially "cheap"
  fast paths like read-only `mode=ro` connections — skip migrations
  and crash with `no such table` against databases that predate a
  schema change. A fast path that skips the DB entirely (file does
  not exist yet) is fine; one that skips the migration step is not.
  Enforced by the semgrep rule `.semgrep/rules/no-raw-sqlite-connect.yml`.
- **Migrations are append-only.** Never edit a shipped migration; add
  a new one with the next version number. Per-chat and catalogue
  databases have separate schema lists in
  `ralphman/migrations/chat_migrations.py` — check which database a
  table belongs to before registering its migration, and let the
  comment state it.
- **Migration comments must say where the table lives** (catalogue vs.
  per-chat database) so the registration list and the code cannot drift
  apart silently.
- **Every schema change needs a step-up test** covering an existing
  database at the previous version, not just fresh-DB builds: fresh
  databases run all migrations from 0, so a missing registration on an
  existing-DB upgrade path passes a fresh-DB test suite silently.

## Failure-logging discipline

- **Never swallow an exception without logging it.** Every `except`
  that discards the exception (bare `pass`, or `return False/None`)
  must emit a log record so the failure is diagnosable after the fact.
- **Best-effort paths log at debug** — deliberate fallbacks (a failed
  publish, a hygiene sweep, a settings lookup) stay silent to the user
  but must be findable in the log: `logger.debug(..., exc_info=True)`.
- **Unexpected failures log at warning/error with `exc_info=True`** —
  a broken hook, a crashed worker, a store error on a path that should
  not fail. Include the identifying id (chat, card, feature) in the
  message.
- **Logging never changes control flow**: a converted site keeps its
  existing swallow / retry / return behavior; only the log record is
  added. Never convert a deliberate best-effort swallow into a re-raise.
- Rollback-on-error paths that re-raise are *not* swallows and need no
  log record (the re-raise is the report).

## Documentation

- Design and architecture documentation lives in the **`docs/`** folder
  at the repository root (e.g. `docs/board-flow.md`,
  `docs/writing-goals.md`). Create the folder
  if it does not exist yet.
- A doc should describe *how the system works and why*, distilled from
  the code and its docstrings — not restate them verbatim. Keep diagrams
  (ASCII or Mermaid) readable in a plain text editor.
- Module-level docstrings remain the primary in-code documentation;
  `docs/` is for cross-cutting views that span multiple modules
  (architecture overviews, flow diagrams, design decisions).
- When a change alters behavior described in an existing doc, update
  the doc in the same commit.

## Icon rendering (client-side)

- `icon()` (static/js/icons.js) returns a **trusted markup string**,
  not a DOM node. Render it via the `html:` prop —
  `h("span", { html: icon("stop-circle", { size: "sm" }) })` — or the
  button-innerHTML pattern (`.icon` guard + innerHTML concat).
- **Never pass `icon()` output as a direct `h()` child**: `h()` turns
  string children into text nodes, so the raw `<svg>` markup renders
  as visible text (a real bug on the feature-card Stop button).
  Enforced by the semgrep rule `.semgrep/rules/icon-not-direct-h-child.yml`.
- Icon-only buttons need `aria-label` + `title`; the svg is
  `aria-hidden`.
- Fuller reference (patterns, anti-patterns, regression-test
  location): `docs/icons.md`.

## Vocabulary (workspace terminology)

- The authoritative table lives in `docs/multi-workspace-plan/01-decisions.md`.
  Summary: **workspace** is the user-facing unit (board + chats + one
  server instance + one code directory); **workspace directory** (or
  workspace root) is the source-code directory a server instance runs
  against (what `paths.ROOT_DIR` is); **control plane** is the future
  thin central server (registry + switcher + supervision); a
  **registry entry** is its per-workspace record; the **data location /
  data dir** (board.db, chats, goal DBs, settings, logs) is strictly
  distinct from the workspace directory.
- Prose discipline: code comments and docs say *workspace directory*
  for the directory and *registry entry* for the config; "workspace"
  unqualified appears only in user-facing strings. The per-turn
  `workspace` tool parameter keeps its name (it is the workspace
  directory for that turn).

## Commit hygiene

- Commit **only when the goal is fully achieved and verified** — never
  mid-work, never with failing tests, never to checkpoint partial
  progress.
- Write a **concise, descriptive commit message** (e.g. what was split or
  changed and why it is safe).
- If a commit's diff **removes a test**, the message must name the
  surviving test that covers the same scenario and show that each
  assertion is present there. Vague claims like "duplicate coverage"
  are not sufficient.
- **Never push to a remote** or publish anything; a local commit is
  sufficient.
- Leave the workspace in a state the next iteration can verify:
  uncommitted work in progress is fine between iterations, but the tree
  should not be left broken.

# AGENTS.md — Project Conventions

Standing guidance for every agent task in this repo. Complements the base
system prompt (tool usage, work loop, promise markers); does not repeat it.

## File size limit

- New Python files and client-side JS/CSS source and tests:
  **max 500 lines**. Enforced by `tests/guardrails/test_file_size_guardrail.py`
  (fails the suite on any over-limit file not in the allowlist). The
  guardrail walks every Python file repo-wide plus JS/CSS under the
  client-side roots (`src/ralphman/static/js`, `src/ralphman/static/css`,
  `src/ralphman/tests`).
- Legacy files are in a grandfathered allowlist; it only shrinks. Never
  add entries (the test rejects it). The JS/CSS allowlist is empty.
- Editing an over-limit file: split it as part of the change if the
  goal allows (extract a cohesive module/package/mixin). Splitting must be
  mechanical — move code without changing behavior (see Pure-refactor).
- Acceptable moves when over the limit:
  1. Trim comments/docstrings — remove redundancy, not information.
  2. Split mechanically by area — cohesive groups to sibling modules
     (precedents: `test_chat_engine.py` → per-area modules sharing
     `chat_engine_helpers.py`; the per-area JS/CSS test-module splits).
  3. Move code/tests to a module where they cohesively belong —
     justification must be cohesion, not line count.
- Fuller reference for the client-side organization and split protocol: `docs/client-side-conventions.md`.
- Never delete tests to reduce line count; never merge a test's assertions
  into an unrelated test (hides the deletion, buries coverage in the wrong
  module). The canonical test-removal rule is in Test discipline.
- Landing "exactly at the limit" is a smell — you optimized the metric,
  not the structure. Prefer a real split over squeezing.

## No goal/file numbers in comments

- Never reference goal/file numbers or other ephemeral work-item
  identifiers in comments or docstrings. Describe the change or behavior
  ("extracted from the server monolith", not "refactor for work item 11").
  Provenance that carries meaning is stated as *what* happened and *why it
  matters*, never as a work-item number.
- New code only; enforced by semgrep rule
  `.semgrep/rules/no-goal-numbers-in-comments.yml` (with fixtures).

## Comments stay in sync with code

- Changing behavior or an invariant → update the comments describing it
  **in the same commit**. Re-check any stated reason ("there is no X
  event, so we poll") whenever that reason could stop being true: a stale
  rationale reads as an authoritative invariant and misleads.
- Prefer comments stating the **current** invariant over history-narration
  or justifications of dead workarounds. Delete stale rationale rather
  than leaving it as archaeology.
- In-code comments stay short; longer prose belongs in `docs/`.

## Pure-refactor discipline

A "pure refactor" goal requires: identical behavior; identical public API
(names, signatures, module paths — re-export moved symbols so existing
imports keep working); unchanged test count (no add/remove/skip/delete);
full suite green. A failing test means the refactor changed behavior —
fix the refactor, not the test. Verify with the full suite, not just
tests you expect to be affected.

## Test discipline

Entry points: `python run_tests.py` (parallel by default) or
`run_tests_parallel.py` directly. All rules apply either way.

- **The shared test bootstrap is the sanctioned path setup.** A new or
  converted test module starts with `from ralphman.testing import
  bootstrap` (see `src/ralphman/testing/bootstrap.py`) and never
  mutates `sys.path` itself; the bootstrap guarantees `src/` and the
  repo root on `sys.path`, idempotently. Test trees are real packages
  (`__init__.py` everywhere); sibling helpers import package-qualified
  (`from ralphman.tests import helper`), never flat. `tests/test_bootstrap.py`
  is its permanent proof. The policy is **no `sys.path` mutations,
  period** — there is no allowlist. The bootstrap is the one sanctioned
  mutation (the semgrep rule excludes it); standalone entry-point
  scripts that must reach the package load the bootstrap module by
  file location (`importlib.util.spec_from_file_location`, see
  `tools/support/check_registry_drift.py`) rather than inserting a
  path entry.
- Run the **narrowest useful test first** for fast feedback; run the
  **full suite before completing the goal** (parallel runner, ~30s wall
  including the JS client suite).
- **Never run raw `python -m pytest` for the full suite**: it is
  sequential (~2.5 min, exceeds the tool timeout), runs modules
  in-process (defeating the runner's per-module isolation), and never
  runs the JS suite. Raw pytest is acceptable only for a single narrow
  module during diagnosis (e.g. `python -m pytest tests/guardrails/test_foo.py`).
  The JS
  suite runs via node automatically and is skipped on machines without
  node; pass `--python-only` only when deliberately isolating a
  Python-only regression.
- **Never weaken an assertion to make a test pass** — never delete, skip,
  loosen, or rewrite expectations just to get green. If a test fails,
  diagnose whether the code or the test is wrong and fix accordingly.
- **A test may only be removed when its scenario *and every assertion*
  are provably covered by a named surviving test, cited in the commit
  message.** "Duplicate coverage" without naming the surviving test and
  showing the assertion there is not acceptable. Moving a test between
  modules requires a cohesion justification, not a line-count one.
- **No test may read or write the real `src/ralphman/data/`** (`chats.db`,
  `board.db`, `settings.json`, pid/log files) — a leak interferes with
  the running server (SQLite I/O errors on shared DB files, consumer
  threads killed, events silently lost).
- **Every test base that can trigger a publish must set the default event
  log on *every* `events_log` module object production code can bind** —
  top-level `events_log`, the `ralphman.events_log` twin, and any other
  alias. They are distinct module objects with separate `_default_log`
  globals; pattern in `coordinator_helpers.py`.
- **Every durable publish payload is built through the
  `events_log/contract.py` `make_*` constructors** — no side hand-rolls
  the shape (dict literal or ad-hoc assembly) at an `events_log.publish`
  / `publish_transition` call or a publish wrapper. The in-memory SSE
  bus (`events.py`) is out of scope: its payloads are not durable rows.
  Mechanically enforced by the `durable-publish-typed-payload` semgrep
  rule (dict-literal payloads only; wrapper payloads are policy's job).
- **A goal serving a page for visual QA must isolate its data dir**: use
  `--data-dir <temp dir>`, `--instance <name>`, or a plain static file
  server; never boot the full `server.py` with default flags (it opens
  the live board/chat/goal databases). Kill any background server you
  spawn before completing the goal. See `docs/data-dir-ownership.md`.
- **Never kill processes by name or class** (e.g. `taskkill /IM <name>`,
  `pkill <pattern>`): a bulk kill takes down the user's processes, the
  running server, and other agents' work. Cleanup is scoped to the exact
  PIDs you spawned (`taskkill /PID <n>`, `kill <pid>`). The rule is
  enforced in every agent prompt too (`src/ralphman/shared/prompts.BULK_KILL_RULE_TEXT`).
- **Sandbox paths with the `paths_snapshot` helpers**
  (`snapshot_paths`/`restore_paths`, `PathsSnapshotMixin`) and the
  `journal_mode="OFF"` seam; never call a bare `paths.configure()` without
  sandboxing `APP_DIR` to a temp dir first.
- The parallel runner isolates test modules into separate processes, so a
  single-module tripwire cannot catch cross-module leaks — the discipline
  must live in each test base, not one guard module.
- **Test bases constructing production services (consumers, watchdogs,
  coordinators, schedulers) must inject fakes at every external boundary**
  — model calls (`classify_fn`/`chat_fn`/`chat=`/`agent_runner=`), HTTP,
  filesystem. A service at its production defaults is one stray event row
  or lazily-resolved `paths` lookup away from a real API call or a real
  `src/ralphman/data/` read; "nothing triggers it today" is not isolation.
  When a seam is missing, add one rather than relying on the default never
  firing.
- **Time-dependent assertions must use the clock seam** —
  `src/ralphman/shared/clock.py`; `FakeClock` from `src/ralphman/shared/testing.py`. Never patch
  `time` globally; never assert on real wall-clock values. Protocol:
  `docs/clock-seam.md`.
- **Every test module that can reach the network must install a fail-fast
  network guard** (`tests/guardrails/network_guard.py` pattern: block
  `socket.create_connection` in `setUpModule`, restore in
  `tearDownModule`). A missed mock should fail immediately, not hang or
  silently hit the configured API. Per-module installation is required;
  the guard itself is shared, not reimplemented.

## Static analysis (ruff and semgrep)

Both run as gates inside the test runner, before any test module
(semgrep immediately after ruff), repo-wide: findings fail the suite
verdict and the exit code. Fix the code, not the config, unless the config itself is
wrong. `--no-ruff` is diagnosis-only; never use it to make a run green.

Ruff:

- Rules in `ruff.toml`; every ignore there carries a comment explaining
  why — read it before adding or removing an ignore. Philosophy: enable
  only rules where every finding is a real bug or a mechanical fix; no
  opinionated rewrite rules (SIM, PTH, ARG, D — they invite churn).
- **Never run a blanket `ruff check --fix .`.** Two disabled rule classes
  are load-bearing:
  - I001 (import sorting) is off because test modules mangle `sys.path`
    *between* import blocks; the fixer moves imports across those inserts
    and breaks the runs (verified). Import order here is load-bearing —
    a human convention.
  - F401/F811 (unused imports) are off because many imports exist purely
    for re-export so existing `from x import y` call sites keep working;
    removing them breaks imports at runtime. Review by hand, never sweep.
- **C901 (complexity) = 60 is a deliberate ratchet**: baseline has three
  functions over the target of 15 (59, 52, 31); the gate blocks any new
  function over 60 or growth past 60. Lower the threshold toward 15 only
  alongside real splits of those three — never by editing call sites to
  look simpler.

Semgrep:

- Convention rules live in `.semgrep/rules/` with their rationale in each
  rule's `message`. Mechanically enforced: raw `sqlite3.connect` in
  feature code (`no-raw-sqlite-connect`), goal/file numbers in comments
  (`no-goal-numbers-in-comments`), `icon()` as a direct `h()` child
  (`icon-not-direct-h-child`), hand-rolled durable publish payloads
  (`durable-publish-typed-payload`), `sys.path` mutations
  (`no-sys-path-mutation`).
- **`no-sys-path-mutation` bans `sys.path.insert`/`append`/`remove`
  repo-wide with no grandfathering** — the one sanctioned mutation is
  the shared test bootstrap (excluded from the rule). The only
  remaining allowlist-gated rule is the flat-import guard in
  `tests/guardrails/test_flat_import_guardrail.py` (a Python guard,
  not a semgrep rule, because the ban is file-class scoped —
  test-tree runtime imports stay allowed — and semgrep allowlists
  exempt whole files, not statements). That guard's list
  (`.semgrep/allowlist-flat-imports.txt`) may only shrink:
  entries may be deleted, never added, and a guardrail test
  enforces the sorted/no-stale/no-growth invariants.
- **Every rule needs fixture tests** (`.semgrep/tests/`, one bad + one
  good) running before the repo scan, so a rule that stops matching fails
  loudly. A new mechanically-checkable convention belongs in a rule with
  fixtures, not only in this file — prose is forgotten mid-context; a
  failing rule is not.
- **Suppressions use a trailing `# nosemgrep: <rule-id>` comment on the
  finding line, with a rationale.** Leading comment blocks do not
  suppress (verified against 1.189). Only sanctioned seams and deliberate
  test proofs get a marker — never to silence a real violation.
- Wrapper: `tools/semgrep_run.py` (semgrep removed `python -m semgrep` in
  1.38; the console script is not on PATH).

## Database connections and migrations

- **Never bypass the store's connection machinery**: every read/write
  goes through the store's own connect path (e.g. `ChatStore._connect_chat`
  / `_catalogue`), which runs schema migrations lazily on first connect.
  Raw `sqlite3.connect(...)` in feature code — especially "cheap"
  read-only `mode=ro` fast paths — skips migrations and crashes with
  `no such table` against databases predating a schema change. A fast
  path that skips the DB entirely (file does not exist yet) is fine; one
  that skips the migration step is not. Enforced by the
  `no-raw-sqlite-connect` semgrep rule.
- **Migrations are append-only**: never edit a shipped migration; add a
  new one at the next version number. Per-chat and catalogue databases
  have separate schema lists in `src/ralphman/migrations/chat_migrations.py`
  — check which database a table belongs to before registering, and say
  so in the comment.
- **Every schema change needs a step-up test** against an existing
  database at the previous version, not just fresh-DB builds: fresh
  databases run migrations from 0, so a missing registration passes a
  fresh-DB suite silently.

## Failure-logging discipline

- **Never swallow an exception without logging it.** Every `except` that
  discards the exception (bare `pass`, `return False/None`) must emit a
  log record.
  - Best-effort paths (deliberate fallbacks: failed publish, hygiene
    sweep, settings lookup) log at debug: `logger.debug(...,
    exc_info=True)`.
  - Unexpected failures (broken hook, crashed worker, store error on a
    path that should not fail) log at warning/error with `exc_info=True`,
    including the identifying id (chat, card, feature).
- **Logging never changes control flow**: a converted site keeps its
  existing swallow/retry/return behavior; never convert a deliberate
  best-effort swallow into a re-raise. Rollback-on-error paths that
  re-raise are not swallows and need no log record.

## Documentation

- Design/architecture docs live in **`docs/`** at the repo root (e.g.
  `docs/board-flow.md`); create the folder if missing. A doc describes *how the system works and why*,
  distilled from code and docstrings — not restated verbatim. Keep
  diagrams (ASCII or Mermaid) readable in a plain text editor.
- Module-level docstrings remain the primary in-code documentation;
  `docs/` is for cross-cutting views (architecture overviews, flow
  diagrams, design decisions).
- When a change alters behavior described in an existing doc, update the
  doc in the same commit.

## Icon rendering (client-side)

- `icon()` (`static/js/icons.js`) returns a **trusted markup string**,
  not a DOM node. Render via the `html:` prop —
  `h("span", { html: icon("stop-circle", { size: "sm" }) })` — or the
  button-innerHTML pattern (`.icon` guard + innerHTML concat).
- **Never pass `icon()` output as a direct `h()` child**: `h()` turns
  string children into text nodes, so raw `<svg>` renders as visible text
  (a real bug on the feature-card Stop button). Enforced by the
  `icon-not-direct-h-child` semgrep rule.
- Icon-only buttons need `aria-label` + `title`; the svg is
  `aria-hidden`. Fuller reference: `docs/icons.md`.

## Vocabulary (workspace terminology)

- Authoritative table: `docs/multi-workspace-plan/01-decisions.md`.
  Summary: **workspace** = the user-facing unit (board + chats + one
  server instance + one code directory); **workspace directory** (or
  workspace root) = the source-code directory a server instance runs
  against (what `paths.ROOT_DIR` is); **control plane** = the future thin
  central server (registry + switcher + supervision); a **registry
  entry** = its per-workspace record; the **data location / data dir**
  (board.db, chats, goal DBs, settings, logs) is strictly distinct from
  the workspace directory.
- Prose discipline: code comments and docs say *workspace directory* for
  the directory and *registry entry* for the config; "workspace"
  unqualified appears only in user-facing strings. The per-turn
  `workspace` tool parameter keeps its name (it is the workspace
  directory for that turn).

## Commit hygiene

- Commit **only when the goal is fully achieved and verified** — never
  mid-work, never with failing tests, never to checkpoint partial
  progress.
- Concise, descriptive commit message (what was split or changed and why
  it is safe).
- A commit whose diff **removes a test** must name the surviving test
  covering the same scenario and show every assertion is present there
  (canonical rule in Test discipline). Vague claims like "duplicate
  coverage" are not sufficient.
- **Never push to a remote or publish anything**; a local commit
  suffices.
- Leave the workspace verifiable by the next iteration: uncommitted
  in-progress work is fine between iterations, but never leave the tree
  broken.

## C# code conventions

These apply to the control-plane port (the C# re-implementation of the
Python control plane; its contract is `docs/control-plane-api.md`). The
Python tree stays Python — these rules never apply to it.

- **Hexagonal architecture + DDD.** Layering:
  - **Host** — composition root and HTTP endpoints; translation only
    (wire formats ↔ application types). Endpoints never contain domain
    decisions.
  - **Application** — use cases and ports (interfaces). Domain types
    live here.
  - **Infrastructure** — adapters behind the ports: SQLite repository,
    process spawner, clock, SSE writer.
- **The Application layer knows nothing about the transport.** The use
  cases could as easily be driven by a CLI or a message-bus handler;
  that they happen to be invoked over HTTP is incidental. So: no HTTP
  status codes, no route/endpoint/JSON/CORS vocabulary — in code,
  comments, or docstrings — anywhere under `ControlPlane.Application`
  (and no HTTP narration in Infrastructure either; a SQLite adapter has
  no business talking about 409s). Transport translation belongs to the
  Host layer and its single mapping table (`UseCaseExecutor`); the
  status-code docs for a named exception live with that table, not in
  the exception's own file. Be pragmatic, not dogmatic: the domain may
  legitimately involve infrastructure-adjacent concepts it owns
  (directories, paths, ports-as-numbers) — the strictness is about
  TRANSPORT details (status codes, wire shapes), and about owning your
  abstractions: ports are declared in Application/Domain and satisfied
  by Infrastructure.
- **Testing: NUnit — not xUnit.** Use a rich DSL for the
  system-under-test and for test-data setup; only data pertinent to the
  test case appears in the test method body.
  - **Named asserts for domain concepts.** Any assertion checking a
    domain concept goes through a named assert (e.g.
    `entry.IsNamed("alpha")`, `assert.IsRejectedAsDuplicateName()`).
    They may start as simple private functions in the test class; once
    one is used across more than one test class the concept is
    suite-wide and it moves into an assertion library that speaks in
    domain concepts, never in primitives — no raw
    `Assert.That(x.Message, Is.EqualTo(...))` scattered at call sites
    for domain rules.
  - **Test data construction: rich data builders.** Classic builder
    pattern for domain data: `With*` methods per field, sane
    domain-valid defaults (random where the domain permits), and static
    factories — `Create()` (empty/default values) and `CreateRandom()`.
    Construction may start as a private well-named factory function;
    once a type's construction is needed in more than one test class it
    promotes to a builder — the same promotion rule as named asserts
    (above). Naked construction of domain data in test bodies is
    chaos; tests speak in the builder's domain language, not primitive
    soup.
  - **Test structure.** One test project per production project
    (contract/characterization test projects are separate and fine as
    they are). Test infrastructure lives in its test project; when a
    need arises to share harness code across test projects, extract an
    `X.TestHarnesses` project (named after the production project whose
    concepts it harnesses) rather than letting test projects reference
    each other directly. Harnesses grow out of demonstrated need, not
    speculatively. Shared test assets for central/kernel-owned concepts
    (value objects, domain entities, kernel ports) live in the harness
    of the project owning the concept, so every test project reaches
    them without test-to-test references.
  - **Clocks.** A clock seam exposes one time source per concept; when
    two seams measure the same thing (e.g. UTC now and Unix seconds)
    they consolidate into one kernel port offering both views. Fake
    clocks offer natural-language convenience methods (e.g.
    `AddOneHour()`) that advance every view the seam exposes
    consistently — tests never poke raw settable fields directly.
  - **Fixture builders over setups/teardowns.** SetUp/TearDown are
    reserved exclusively for truly cross-cutting concerns (one place
    for the whole test base — e.g. process lifecycle); individual
    tests get their SUT from rich fixture BUILDERS that set up
    everything that particular fixture needs. Policy: zero shared
    state between tests — not even state that hypothetically gets
    reset by setup/teardown.
  - **Shared kernel.** Truly shared abstractions and contracts (fan-in
    candidates: `IClock` and friends), shared value objects, and truly
    shared domain entities live in a shared kernel usable across
    domains/projects/solutions. Eligibility rule: high FAN-IN is a
    good candidate; anything with high fan-out (pulls in many other
    things) is disqualified.
- **Endpoints invoke use cases through `UseCaseExecutor`** (Host
  `Execution/`): the global exception→status mapping lives in ONE
  table there, endpoints stay translate-only, and no endpoint method
  carries a per-route try/catch ladder (route-shaped success quirks and
  route-shaped error messages are the exception, justified in-place).
  Middleware was considered and rejected: per-route transparency
  matters more than one less line, and the executor is the seam for
  future cross-cutting policy (logging, validation, governance) on
  use-case invocation.
- **Structured logging.** Application code logs through the `ILog`
  port with message templates plus named placeholders
  (`log.Warning("Launch refused for workspace {WorkspaceId}", id)`),
  never interpolated or concatenated strings; the host adapter
  forwards template, args, and exception to `ILogger` as-is so the
  structured payload survives downstream.
- **Every logger carries a category, supplied at construction.**
  An `ILog` instance is minted for a named domain category (e.g.
  `ControlPlane.Peers`) at registration; there is no
  category-less default registration, so a component cannot log
  without saying under whose name. Host code never touches
  `ILoggerFactory`/`ILogger` directly — the only legitimate
  `ILogger` usage lives inside the adapter and the category-minting
  registration. Categories make logs traceable; uncategoryd logging
  is a hygiene violation.
- **Cross-cutting concerns go through framework seams, not shared
  helpers.** A shared static helper called from multiple endpoints
  for something the framework already handles globally (JSON
  serialization/content type, and the like) is a Python-shaped
  anti-pattern: configure it once at the composition root or rely on
  the framework default. If parity during the strangler migration
  genuinely requires a hand-rolled seam the framework cannot provide,
  raise it with the user before building it — do not smuggle the
  pattern in.
- **Dependencies are conservative.** The approved set for the control
  plane: ASP.NET Core (framework, no NuGet), Microsoft.Data.Sqlite (the
  only runtime NuGet dependency), NUnit (test-only). No ORM — the
  repository pattern (`IWorkspaceRepository` and friends) abstracts
  database access. Adding ANY new NuGet dependency, or hand-rolling
  something a known library already does, requires consulting the user
  first.
- **Code values, in order of application:** composability, cohesion,
  simplicity, readability.
- **Port the INTENT, not the Python shape.** Do not project Python
  concepts into C#: no module-singleton stashing on a paths object, no
  sys.path twin-binding workarounds, no mirroring the Python `registry/`
  package as namespaces. Where Python's structure is a workaround for
  Python's weaknesses, do not port the workaround.
- **Async C# is the default.** Modern asynchronous C# throughout:
  I/O-bound work (database commands, process spawn/stop, streaming) is
  `async Task`/`ValueTask` all the way down; endpoints and use cases
  are async; the host runs via `await app.RunAsync()`.
  - A CancellationToken flows to all plausibly-async boundaries —
    including in-memory loops (heartbeat, SSE, stop-wait loops,
    sleeper): an in-memory implementation today may become durable
    tomorrow, and the signature should not need surgery.
  - Temper it: something that can truly never be asynchronous (clocks,
    interval getters) stays synchronous. Async is for plausibly-async
    things, not everything.
  - `Thread.Sleep` is an anti-pattern in modern C#: `Task.Delay` (which
    accepts a CancellationToken) is the preferred wait primitive.
- **File layout.** The codebase must be navigable by convention:
  files/classes named after what they contain (`IdAdapters.cs`,
  `TimeAdapters.cs`), never grab-bags like `Adapters.cs`; related
  adapters get their own nameable files.
- **One level of abstraction per function; coordination is reserved
  for higher-order functions.** A function whose job is coordination
  (a use case, an endpoint handler) should compose calls to lower
  functions that each do exactly one thing — and must not itself mix
  in the mechanics of those things (locking, housekeeping, resource
  juggling). Each abstraction level — module, class, method — gets
  its own single job. Concrete tell: a variable declared in one
  scope, assigned inside a lock/control-flow block, and decided on
  afterwards is a level boundary that should become a method
  returning the value — the caller then works with a clean value,
  never one populated by the control flow around it. Applied as a
  preference, not an audit hammer: subtle and opinionated by nature;
  the coordination rule above is the practical enforcement point.
- **Control flow and state.** Prefer early returns (and early breaks)
  over deep nesting and over long mutate-then-check bodies. In async
  iterators the early-return primitive is `yield break` — it counts as
  an early return; the rule below is not a license against it.
  ANTI-PATTERN — mutation as control flow: declaring a variable,
  mutating it as the method proceeds, and deciding based on the mutated
  state afterwards — especially re-reading a condition (a
  CancellationToken a timer can flip, a flag set elsewhere) after the
  fact to decide what happened. Decisions belong where the information
  is known: capture the outcome once (e.g. at the exception site) and
  branch on the captured outcome. Sanctioned exception: mutation is
  fine when it is necessary for implementing an algorithm —
  accumulation in a loop, building a collection, single assignment from
  an exception site. The rule targets mutation used AS CONTROL FLOW,
  not algorithm mechanics.

## Migration hygiene

Rules for the strangler migration from the Python control plane to the
C# one (settled at the migration kickoff; the contract each side must
honour is `docs/control-plane-api.md`):

- **The Python control plane stays untouched while the port runs.** Do
  not modify `control_plane.py` or `src/ralphman/registry/` to
  accommodate the C# work.
- **Both implementations serve the same `registry.db` schema** — same
  file, append-only migrations — so either implementation can be
  launched against one data dir at a time (subject to the data-dir
  lock's single-writer rule).
- **Parity is proven by the contract test suite**, run against EITHER
  implementation — never by code review.
- **Documented divergence: `launch_command` at launch.** The C#
  implementation ignores the registry field `launch_command` when
  launching an instance: it still validates and stores the value
  (schema parity) but never acts on it, and logs a warning when
  launching an entry whose `launch_command` is non-empty. The Python
  plane honors the field. The sole user (who never uses the field) has
  accepted this asymmetry; the field is ripped out later, when the
  Python plane is gone.
- **Commits: local only, never push** — per the existing commit
  hygiene above; the rule is unchanged during the migration.

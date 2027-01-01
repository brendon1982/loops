# C# migration lessons

What the control-plane port (the first C# migration in this repo) taught
about running the migration itself, plus an index of where each codified
technical lesson lives. Written for the agent that starts the RalphMan
backend port; the durable *conventions* live in `AGENTS.md` ("C# code
conventions", "Migration hygiene") and the board-mechanics lessons in the
`working-with-the-board` skill — this doc is the migration-specific
experience that neither carries.

## The choreography that worked

The control-plane port ran as one feature with a chain of goals, each
`depends_on` the previous. The sequence that proved itself:

1. **Contract doc first.** `docs/control-plane-api.md` distilled the
   Python behavior into a parity spec *before* any C# code. Every later
   goal was validated against it; the parity proof was "the same test
   suite green against both implementations," not code review.
2. **Vertical slice early.** Scaffold + one registry CRUD slice serving
   the existing UI shell. Visible signal within the first two goals.
3. **Per-module goals, mirroring the Python package's intent
   decomposition** (not its module boundaries — see "Port the intent"
   in AGENTS.md). Each goal independently testable, chained in order.
4. **Parity/proof goal last.** All cross-cutting verification lives in
   the final goal so earlier goals' success criteria never reference a
   suite that cannot pass yet (a goal chasing a red suite stalls — see
   the skill's "Scope each goal's verification" bullet).
5. **Reviews between goals.** Each done goal was reviewed on its diff
   before the next built on it; user-filed findings became goals or
   comments on the running goal, never silent drift.

## Process lessons (what bit us)

These cost real time during the port. The board-mechanics versions are
codified in the `working-with-the-board` skill; this is the war story
behind them.

- **Lost iterations destroy in-flight work.** Three separate times a
  running loop was stopped mid-iteration (user stop, server restart),
  leaving uncommitted or half-applied changes in the worktree and
  findings that existed only in a progress note. The fixes that
  survived were the *diagnoses* (socket pooling, shlex paths), not the
  code. Mitigation: the next run re-checks `git status` before trusting
  any note; treat a stopped iteration's findings as claims to re-verify.
- **Inverted `depends_on` links schedule chaos.** A chain linked in the
  wrong direction is a cycle, not a reorder — the scheduler then grabs
  goals out of order and each has to be stopped by hand. Always verify
  link direction from each goal's perspective after creating a chain.
- **Success criteria must be provable by the goal that owns them.** The
  CORS goal's criterion ("contract suite proves byte-identical headers")
  referenced a suite that could not pass against the Python plane until
  the parity goal ran — so the loop chased red it was not allowed to
  fix. Scope verification per goal; batch cross-implementation proofs
  into the final goal.
- **Draft features are the parking brake.** While orchestrating, a
  second feature left in `draft` kept the scheduler from racing it
  against the running feature's chain. The pickup rule makes draft a
  hard gate — use it deliberately.
- **Consult dependencies in batches.** The user's rule is "consult
  before adding a NuGet package or hand-rolling a known solution."
  Batching the shortlist (ASP.NET Core framework + Microsoft.Data.Sqlite
  + NUnit, no ORM) into one approval worked; per-goal nagging would not
  have. Propose the full dependency set up front for any new port.

## Technical gotchas index

Where each hard-won technical lesson is codified, so a future agent
finds it without grepping:

| Gotcha | Where it lives |
|---|---|
| Python plane speaks HTTP/1.0, closes after one response — .NET test client must disable connection pooling | `ControlPlaneClient.cs` comments; contract doc "Parity validation" |
| Backslash Windows paths get mangled by Python's POSIX shlex tokenization — use forward slashes in fixture launch commands | `ControlPlaneHostFixture.cs` comments |
| `System.Net.ServerSentEvents` is framework-built-in but has no comment-frame facility; `: ping` needs a custom `SseItem`; byte-serializer caveats | `PeersStreamHub.cs` comments; contract doc "Peers SSE frame format" |
| Windows detached spawn needs `CREATE_NEW_PROCESS_GROUP` (console-broadcast pitfall) | `DetachedProcessSpawner.cs`; contract doc "Launch and supervision" |
| C# `Process.Kill()` == Python `terminate()` (hard kill); graceful-stop semantics port directly — do not "improve" mid-migration | contract doc "Launch and supervision" |
| Data-dir lock stamp wire shape is shared between implementations — both planes refuse to start on a locked dir | `DataDirLock.cs`; contract doc "Data-dir lock" |
| Launcher-log line format is part of the evidence taxonomy — pin it, don't improvise | contract doc "Launcher log" |
| `launch_command` divergence: C# ignores it at launch (store + warn), Python honors it; rip out when Python plane is gone | AGENTS.md "Migration hygiene"; contract doc |
| Drift verdict may differ (Python "drift" vs C# "ok") for an unparseable template — accepted | contract doc drift section |

## Porting notes for the backend

- The control plane was a clean seam because it touched no board/chat/
  inference code and its outward contract was pure HTTP + SSE. The
  backend port will not be that clean — expect the contract doc phase to
  be larger and the parity suite to need more fixtures.
- The hexagonal decomposition (Host / Application / Infrastructure /
  Kernel) held up; the Kernel (fan-in-only shared contracts: clock, id
  generator) is the pattern to reuse.
- Where Python's structure is a workaround for Python's weaknesses
  (module-singleton stashing on `paths`, sys.path twin-binding, lazy
  singletons), do not port the workaround — AGENTS.md "Migration
  hygiene" says this explicitly; the control plane proved it.
- Keep the Python implementation untouched and working throughout; the
  C# one lives in a sibling top-level directory; rollback is "launch the
  Python one."

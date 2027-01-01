# Control Plane (C#)

The C# re-implementation of the control plane (strangler migration from
the Python one). Architecture and conventions: the "C# code conventions"
section of the repo's `AGENTS.md`; the API contract: `docs/control-plane-api.md`.

## Layout (hexagonal layering)

- `src/ControlPlane.Host` — composition root: minimal-API wiring, DI
  registration, CLI arguments (`--host`, `--port`, `--data-dir`).
  Translation only; no domain decisions.
- `src/ControlPlane.Application` — use cases, ports (interfaces), and
  domain types. References nothing (no ASP.NET, no SQLite).
- `src/ControlPlane.Infrastructure` — adapters behind the ports
  (SQLite repositories, process spawner, clock, SSE writer,
  data-dir lock).
- `tests/ControlPlane.{Application,Infrastructure,Host}.Tests` — NUnit
  unit tests, one project per production project (no test project for
  the kernel: it is ports only and has no direct tests).
- `tests/ControlPlane.Kernel.TestHarnesses` — shared test fixtures and
  fakes used by more than one test project.
- `tests/ControlPlane.ContractTests` — the contract suite: same
  assertions against either implementation (default: boots the C#
  host; `CP_BASE_URL=python`: boots the Python plane; a URL: an
  external target). Procedure and last-run evidence: the "Parity
  validation" section of `docs/control-plane-api.md`.

Dependency direction: Host → Application + Infrastructure;
Infrastructure → Application; test projects → all.

## Dependencies

Approved set only (per `AGENTS.md`): ASP.NET Core (framework, no
NuGet), Microsoft.Data.Sqlite (the only runtime NuGet dependency, in
Infrastructure), NUnit + NUnit3TestAdapter + Microsoft.NET.Test.Sdk
(test projects). Adding any new NuGet package requires consulting the
user first.

## Build / test

From this directory (or pass the solution path from the repo root):

```
dotnet build
dotnet test
```

SDK assumption: developed and verified against .NET SDK 10.0.404
(`net10.0` target). No `global.json` pins the version; any SDK able
to build `net10.0` works.

## Running the host

```
dotnet run --project src/ControlPlane.Host -- --host 127.0.0.1 --port 5099 --data-dir %TEMP%\cp-dev
```

`GET /api/health` returns 200 JSON (C#-only; the Python plane has no
health route). `--data-dir` relocates the data dir (registry, launcher
logs); `--static-root` (or `CONTROL_PLANE_STATIC_ROOT`) points at the
repo's `src/ralphman/static` tree. A contended data-dir lock (the same
`server.lock` the Python plane honors) refuses the start with an
actionable message on stderr, exit 1.

## Data-directory rule

Contract and integration tests must **never** touch the real
`src/ralphman/data/` (board.db, chats, goal DBs, settings, pid/log
files) — always a temp data dir. This mirrors the Python test
discipline: a leak interferes with the running server. Kill any
background server a verification step spawns by its exact PID.

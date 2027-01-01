# Control Plane API Contract

The distilled contract of the Python control plane (`control_plane.py` +
`src/ralphman/registry/`): every route, payload shape, status code, the
peers SSE frame format, the registry schema, the launcher-log format,
create-time default resolution, and the data-dir lock. This is the spec
the C# port must honor (see the "Migration hygiene" section of
`AGENTS.md`); it is the control-plane sibling of
`docs/backend-boundary-contract.md`, which covers the full workspace
server — the two surfaces never overlap (`/api/workspaces*` is absent
from the workspace server by construction; the control plane serves no
board/chat/log/settings routes).

Sources this doc was distilled from: `control_plane.py` (router, CORS
scoping, lock, shutdown), `registry/routes.py` (status-code mapping),
`registry/store.py` (validation), `registry/launch.py` (supervision +
launcher log), `registry/backchannel.py` (peers SSE),
`registry/defaults.py` (create defaults), `registry/drift.py`,
`migrations/registry_migrations.py` (schema), `data_dir_lock.py`.

## Conventions

- Registry entry ids are **uuid4 hex, 32 lowercase characters**
  (`^[0-9a-f]{32}$`). Any other value on a lookup path is a 404 —
  including the literal `drift` segment, which the router checks
  before id lookup so the aggregate endpoint stays reachable.
- JSON responses are `application/json; charset=utf-8`. Errors are
  `{"error": "<message>"}`.
- Request bodies are JSON objects. Unread bodies are drained on 404
  paths (Windows resets the connection otherwise).
- Timestamp fields (`created`, `updated`) are epoch-seconds floats from
  the clock seam; they are store-owned and never accepted from a request
  body.
- Status-code mapping for the CRUD routes:
  - `WorkspaceNotFoundError` → **404**;
  - `DuplicateEntryError` (name or data-dir collision) → **409**;
  - `RegistryError` / malformed JSON / wrong types / unknown fields →
    **400**.

## Routes

All paths are relative to the control plane's origin (default
`http://127.0.0.1:8100`). `GET /` and `/index.html` serve the control
plane's HTML shell; other non-API GETs fall through to static files.
POST/PUT/DELETE that match no route get a JSON 404.

### GET `/api/health` — liveness ping (C# host only)

**200** with a small JSON ping payload (`{"status": "pong",
"timestamp": <ISO instant>}`). The Python plane serves no
health route by construction; the suite's readiness probe therefore
uses `GET /api/workspaces` (200 with the `workspaces` payload) so the
same check passes against either plane. Everything else in this doc
is the shared contract.

### GET `/api/workspaces` — list

`{"workspaces": [<entry>, ...]}`, ordered by `name COLLATE NOCASE`.
An entry is the full row: `{id, name, workspace_directory, data_dir,
worktree_root, dist_dir, launch_command, port, created, updated}`.

### POST `/api/workspaces` — create

Body carries any of the updatable fields (see PUT); `name` is required
and `data_dir` / `port` may be omitted (see "Create-time defaults"
below). Unknown fields are rejected with 400 (strict create validation).

- **201** with the created entry on success.
- **409** on a name or data-dir collision (`DuplicateEntryError`).
- **400** on any validation failure (missing name, unknown fields, bad
  types, port out of range, no free port in the scan range).

Broadcasts a fresh peers snapshot to every open SSE stream on success.

### GET `/api/workspaces/<id>` — one entry

The entry object. **404** if the id is unknown/malformed. This route is
one of the CORS-scoped identity back-channel routes (see "CORS" below):
a successful (200) response carries `Access-Control-Allow-Origin: *`;
errors do not.

### PUT `/api/workspaces/<id>` — update

Body carries any subset of the updatable fields
(`name, workspace_directory, data_dir, worktree_root, dist_dir,
launch_command, port`); unknown fields are rejected with 400. Semantics:

- `null` (or absent) on a field means "leave unchanged".
- `worktree_root: ""` explicitly disables the worktree feature;
  `dist_dir: ""` and `launch_command: ""` explicitly return the entry
  to the derived defaults — all three are values, not "unchanged".
- Uniqueness is checked excluding the entry being updated.

**200** with the updated entry; **404** unknown id; **409** collision;
**400** validation failure. Broadcasts peers on success.

### DELETE `/api/workspaces/<id>` — forget one entry

- **200** `{"ok": true}` on success. The workspace's data location is
  NOT touched — deleting the entry forgets the workspace; it never
  deletes its board/chat/goal data.
- **404** unknown id (including a lost race against a concurrent
  delete).
- **409** while the entry's instance is **running under this control
  plane's management** (the launch manager's pid-liveness check). An
  externally started server on the entry's port does not block
  deletion.
- Broadcasts peers on success.

### GET `/api/workspaces/drift` — registry-wide drift check

> **Divergence (C# port):** the Python check also flags an
> unparseable `launch_command` template (shlex). The C# plane never
> parses that field (validated and stored for schema parity, never
> acted on — see "Migration hygiene" in `AGENTS.md`), so it omits that
> finding. Every other rule and the finding strings are identical. The
> verdict may therefore differ — "drift" in Python, "ok" in C# — for
> an entry with a malformed template. Accepted; the field is ripped
> out when the Python plane is gone.

`{"verdict": "ok"|"drift", "checked": <n>, "entries": [<report>, ...]}`
— one per-entry report in registry order (name order); aggregate
verdict is `drift` iff any entry drifted.

### GET `/api/workspaces/<id>/drift` — one entry's drift report

```
{"workspace_id": "<id>", "name": "<name>",
 "verdict": "ok"|"drift", "findings": ["...", ...],
 "checked": {"workspace_directory": "<path>", "data_dir": "<path>",
             "dist_dir": "<path>", "worktree_root": "<path>"}}
```

`findings` is empty exactly when the verdict is `ok`. Checks:
`workspace_directory` and `data_dir` must be non-empty, absolute, and
exist on disk; `dist_dir` and `worktree_root` are checked only when
non-empty; a non-empty `launch_command` must be parseable as argv
(shlex), else a finding. **404** unknown id; drift itself is always a
200 payload, never an error status.

### GET `/api/workspaces/<id>/status` — one instance's status

```
{"workspace_id": "<id>", "name": "<name>",
 "status": "running"|"stopped", "managed": <bool>, "pid": <int|null>,
 "port": <int>, "last_error": null}
```

`running` reflects the pid-liveness probe of a process THIS control
plane spawned; `managed` says whether it is managed at all — an
externally started server on the entry's port is never adopted. The
manager holds no persistent state: after a control-plane restart,
previously launched instances report stopped. **404** unknown id.

### GET `/api/workspaces-status` — aggregated status

`{"statuses": [<status object per entry>, ...]}` for every registry
entry, in registry (name) order. One request for the switcher view.

### POST `/api/workspaces/<id>/start` — launch one instance

Launches a detached `server.py` (see "Launch and supervision"). The
response is the instance's status object (the shape above):

- **200** when the status is `running` — the normal success path.
- **500** with the status payload when the spawn succeeded but the
  process already reports `stopped` (died between spawn and probe) —
  reported, not hidden.
- **409** when the instance is already running (`RuntimeError` from the
  manager) or the spawn fails (`OSError`); the instance state is
  unchanged.

Broadcasts peers only on a `running` result.

### POST `/api/workspaces/<id>/stop` — stop one instance

Graceful first (terminate), process kill only as fallback after the
grace period (10 s); a no-op that still returns the status object when
the instance is not running. **200** with the status object; **409** on
a manager failure. Broadcasts peers.

### GET `/api/workspaces/<id>/peers` — back-channel peer list

`{"peers": [{"id", "name", "port", "running"}, ...]}` — every registry
entry EXCEPT the caller's; `running` is the manager's pid-liveness
answer. **404** unknown id. CORS-scoped (see below).

### GET `/api/workspaces/<id>/events` — back-channel peers SSE stream

SSE stream of peers snapshots for this workspace's page. **404**
unknown id. Response headers:

```
Content-Type: text/event-stream; charset=utf-8
Cache-Control: no-cache
Connection: close
Access-Control-Allow-Origin: *
```

Frames (see "Peers SSE" below). Exits on client disconnect or control-
plane shutdown; a shutdown requests exit on every open stream rather
than letting it wait out the heartbeat.

## Peers SSE frame format

The stream (`registry/backchannel.py`) is a small in-memory event bus —
these payloads are NOT durable event-log rows.

- **First event** after connect: the current FULL snapshot as
  `event: peers_snapshot`. The subscription is established BEFORE the
  first snapshot is written, so an update cannot slip between snapshot
  and subscription; a subscriber that briefly sees a duplicate snapshot
  is harmless because frames are replace-wholesale.
- **Every registry change** (successful create / update / delete /
  instance start-that-runs / instance stop) broadcasts
  `event: peers_updated` with a fresh FULL snapshot
  (`{"peers": [...]}` computed per subscriber, excluding that
  subscriber's own id) — **replace-wholesale semantics, never diffs**.
  A publish failure never breaks the mutation that already succeeded.
- **Heartbeat**: a `: ping\n\n` comment frame every **15 seconds** of
  silence, keeping the connection (and intermediaries) honest.
- Frame shape: `event: <type>\ndata: <json>\n\n`, one write per frame,
  flushed.

## CORS scoping

`Access-Control-Allow-Origin: *` is emitted on **exactly three routes**,
all id-scoped read-only GETs — registry ids are uuid4 and treated as
non-secret capabilities under the desktop loopback threat model:

1. `GET /api/workspaces/<id>` — the identity back-channel, and only on
   a **200** response (list/CRUD/drift/status and every error stay
   header-free);
2. `GET /api/workspaces/<id>/peers`;
3. `GET /api/workspaces/<id>/events` — the SSE route sends its own `*`
   header.

Every other route on the control plane stays same-origin and emits no
CORS headers. The header state is reset per request so a keep-alive
client cannot inherit the previous response's CORS state.

## Registry schema

One SQLite database — `registry.db` in the control plane's data dir
(default `ralphman/data`; `--data-dir` relocates it) — never inside any
workspace's data location. Schema registered as `"workspace-registry"`
(`migrations/registry_migrations.py`), **append-only migrations**:

Table `workspaces`, one row per registry entry:

| Column | Type | Notes |
| --- | --- | --- |
| `id` | TEXT PRIMARY KEY | uuid4 hex |
| `name` | TEXT NOT NULL | unique, case-insensitively (store check) |
| `workspace_directory` | TEXT NOT NULL | absolute, existing (drift-checked) |
| `data_dir` | TEXT NOT NULL | absolute, unique across entries (normcase-compared) |
| `worktree_root` | TEXT NOT NULL DEFAULT '' | absolute or `''` (feature disabled); NOT NULL DEFAULT so every row participates in uniqueness |
| `dist_dir` | TEXT NOT NULL DEFAULT '' | migration 2; absolute or `''` (control plane's own checkout runs the instance) |
| `launch_command` | TEXT NOT NULL DEFAULT '' | migration 2; argv template or `''` (derived command) |
| `port` | INTEGER NOT NULL | 1–65535 |
| `created` | REAL NOT NULL | epoch seconds, clock seam |
| `updated` | REAL NOT NULL | epoch seconds, clock seam |

Unique indexes: `workspaces_name_unique (name)`,
`workspaces_data_dir_unique (data_dir)` — they back the store's
pre-write uniqueness checks at the database level, so a raced writer
fails loudly instead of silently duplicating. List order is always
`ORDER BY name COLLATE NOCASE`.

### Field validation (store layer, `registry/store.py`)

- `name`: non-empty string (stripped); unique across entries compared
  case-insensitively (`DuplicateEntryError` → 409).
- `workspace_directory`, `data_dir`: non-empty strings that pass
  `os.path.isabs` (relative paths are rejected, not resolved) and are
  stored as `os.path.normpath` of the stripped value; `data_dir` must
  not collide with another entry's (`normcase`-compared) → 409.
- `worktree_root`: optional; absent → `''`; `''`/whitespace → `''`
  (feature disabled); else must be an absolute path.
- `dist_dir`: optional, same shape as `worktree_root`.
- `launch_command`: optional; absent/blank → `''`; must not contain
  double-quote or single-quote characters (the template is split with
  shlex POSIX rules, so quotes would be re-interpreted as shell-style
  quoting and the stored template and spawned argv would diverge).
- `port`: integer (booleans rejected), 1–65535.

## Create-time defaults and race-retry

`data_dir` and `port` may be omitted on create (`null`/absent). They
are resolved BEFORE validation, so the resolved values pass the normal
checks above and are stored like any explicit value. Updates and
explicit values are untouched. Resolution happens only at create time
(`registry/defaults.py`).

- **Default data dir**: `<platform application-data root>/RalphMan/
  workspaces/<slug>` — Windows `%APPDATA%` (fallback `~`), macOS
  `~/Library/Application Support`, Linux `~/.local/share`. The slug is
  the workspace directory's basename (trailing separators stripped,
  empty basename → the path itself), lowercased, with runs of
  non-alphanumerics collapsed to `-`; an empty result falls back to
  `root`. A collision with an existing entry's data dir (normcase)
  gets a deterministic `-2`, `-3`, ... suffix until unique. The
  directory is NOT created — pure string computation.
- **Default port**: the smallest integer in `[8000, 65535]` that is
  both unclaimed by the registry AND passes a best-effort OS
  availability probe (a loopback `127.0.0.1` bind that must succeed;
  any `OSError` — privileged port, Hyper-V/WinNAT excluded range —
  means "skip", never a hard error). A registry port is skipped
  without consulting the probe. A range dense enough to exhaust the
  scan raises `ValueError` → **400**.
- **Race-retry policy**: the resolution scan and the INSERT are not one
  atomic transaction; a concurrent writer can commit between them.
  When a DEFAULT-resolved field violates uniqueness (surfacing as
  either the store's pre-write check or the unique-index backstop),
  the defaults are re-resolved against the fresh registry state and
  the insert retried, up to **3 attempts total**; exhausting them
  re-raises the last error (409). **Explicit values are never
  retried** — a caller-supplied collision stays the normal 400/409.

## Launch and supervision

`registry/launch.py` (`LaunchManager`) launches one detached
`server.py` per registry entry; the process-spawn boundary is
injectable (tests never boot a real server).

- **Detached spawn**: Windows `CREATE_NEW_PROCESS_GROUP` / POSIX
  `start_new_session`, so killing the control plane cannot orphan the
  instance trees and stopping one instance cannot signal its siblings.
- **Derived launch command** (when `launch_command` is empty):
  `python <server.py> --root <workspace_directory> --data-dir
  <data_dir> --port <port>` plus
  `--control-plane-url <base>/api/workspaces/<id>` when the control
  plane knows its bound address. `<server.py>` lives in the entry's
  `dist_dir` when set, else the control plane's own checkout
  (`src/ralphman/`). A declared `launch_command` template wins
  **wholly**: derived flags (including `--control-plane-url`) are NOT
  appended on top of it; it is split with shlex POSIX rules. The
  derived command deliberately does NOT pass `--instance` (the flag
  suffixes the data-dir filenames; each workspace owns one data
  location with default unsuffixed names).
- **Liveness** is a read-only pid probe, never a signal-0 kill on a
  Windows-reachable path. The manager holds no persistent state: a
  control-plane restart reports externally-started instances as
  "not managed", never adopts them.
- **Graceful stop**: terminate, poll for exit at 0.1 s intervals,
  force-kill after a **10-second** grace period. Once the process is
  gone the exit line is appended, completing the evidence pair.

> **C# port divergences** (settled in `AGENTS.md` "Migration hygiene"
> and this port):
> - `launch_command` is **never** honored by the C# plane — it is
>   validated and stored (schema parity) but the derived command is
>   always used, with a warning logged at launch time. The
>   "template wins wholly" rule above applies to the Python plane
>   only.
> - On Windows .NET, `Process.Kill()` (the graceful request) and the
>   fallback kill are both hard kills — same for Python's
>   `terminate()`; the grace-poll structure and payload parity are
>   unchanged. The accepted asymmetry is deliberate; parity first.

### Launcher log

Every launch appends to `<name>-launch.log` in the **control plane's
own data dir** (filename template `<instance name>-launch.log`), one
timestamped line per record, timestamp format `%Y-%m-%d %H:%M:%S`:

```
[<ts>] launching: <argv, space-joined>
[<ts>] launching: pid=<pid>
```

The pid evidence rides the same `launching:` prefix (the plane records
it as a one-element argv line) — both planes write the identical shape.

A stop appends, in order:

```
[<ts>] stop requested (pid=<pid>)
[<ts>] server exited with code <returncode>
```

Evidence taxonomy: a launch line with no matching exit line is the
signature of a hard external kill; a clean stop shows the stop request
plus the exit line. (`server.py`'s own console output is appended
verbatim between them by the server-side process.) Launcher-log
writes are best-effort: a failure never takes down a launch or stop,
but is logged.

## Data-dir lock

The control plane holds the same hard single-writer lock a workspace
server takes, over its OWN data dir (`data_dir_lock.py`):

- `server.lock` inside the data dir — an OS-level advisory lock
  (`LockFileEx` on Windows, `fcntl.flock` on POSIX) over the whole
  file; contents unused. The OS enforces it and it dies with the
  owning process, so a crashed holder can never leave the data dir
  permanently un-bootable.
- `server.pid` — metadata only (owning PID + ISO start time), kept
  OUTSIDE the locked file because a Windows byte-range lock denies
  even reads to the locked region while a holder is alive.
- A contended start refuses with `DataDirLockedError` (the control
  plane prints the actionable message to stderr and exits 1) UNLESS
  the stamped holder PID is verifiably dead — then the takeover
  proceeds, logged at warning level, and the stamp is replaced. A live
  holder is never stolen from.

Because both implementations serve the same `registry.db`, exactly one
of them may run against a given data dir at a time (the lock covers
the whole directory, not just the registry file).

## Shutdown

On SIGTERM/normal exit the control plane asks every launched instance
to stop (courtesy — the instances are detached siblings; a control
plane that dies leaves them running), then releases the data-dir lock
in that order. Open peers SSE streams are asked to exit promptly on
shutdown.

## Parity validation

The same contract suite (`control-plane/tests/ControlPlane.ContractTests`)
runs against either implementation; "launch either control plane" is a
demonstrated property, not an intention. The target is selected by the
`CP_BASE_URL` environment variable read by the fixture
(`ControlPlaneHostFixture`):

- **Unset (default run)** — the suite boots the built C# host itself on
  a free port with a fresh temp data dir (`ControlPlane.Host.exe`,
  built by `dotnet build` first) and tears it down after the run.
- **`CP_BASE_URL=python`** — the suite boots the Python plane itself
  (`ControlPlanePythonLauncher`): `python -m ralphman.control_plane
  --host 127.0.0.1 --port <free> --data-dir <fresh temp dir>` from the
  repo root with `PYTHONPATH=<repo>/src`, waits for `GET
  /api/workspaces` to answer 200, and kills the process tree on
  teardown. Supervision stubbing differs per target: the C# host
  spawns the stub through its `CONTROL_PLANE_STUB_SPAWN` seam, while
  the Python plane gets the stub through the entry's `launch_command`
  template (forward slashes on Windows — shlex treats a backslash as
  an escape character; quotes are forbidden by store validation).
- **`CP_BASE_URL=<url>`** — every assertion points at an EXTERNALLY
  booted plane; the suite does not own its lifecycle or data dir.

Run the suite from the repo root (PowerShell, so the env var does not
leak into the caller's shell):

```
# C# target (default): the fixture boots the host
dotnet test control-plane/tests/ControlPlane.ContractTests

# Python target: the fixture boots the Python plane
$env:CP_BASE_URL = "python"
dotnet test control-plane/tests/ControlPlane.ContractTests
Remove-Item Env:CP_BASE_URL
```

Client note: the .NET test client disables connection pooling
(`PooledConnectionLifetime`/`IdleTimeout` = zero). The Python plane is
an HTTP/1.0 `ThreadingHTTPServer` that closes each connection after one
response; a pooled client reuses the dead socket and every other
request dies with "response ended prematurely" — a client artifact,
not a plane divergence.

Evidence of the last full parity run (both targets, same suite, same
assertions):

| Target | Command | Result |
| --- | --- | --- |
| C# host (default) | `dotnet test control-plane/tests/ControlPlane.ContractTests` | 33/33 passed |
| Python plane (`CP_BASE_URL=python`) | same command + env var | 33/33 passed |

Data-dir lock cross-check (both directions, same temp data dir): with
the C# host holding the lock, the Python plane refuses to start on the
same data dir (exit 1, reading the C#-written `server.pid` stamp); with
the Python plane holding it, the C# host refuses identically. The lock
files (`server.lock` / `server.pid`) are shared by both
implementations.

Settled divergences (each confirmed by the suite passing against both
planes): `launch_command` ignored at launch by the C# plane (stored +
warning at launch, never acted on); the C# drift check omits the
unparseable-template finding (it never parses the field); the C# host
adds `GET /api/health` (documented above). Everything else — route
surface, payloads, status codes, launcher-log shape, lock semantics —
is byte-identical.
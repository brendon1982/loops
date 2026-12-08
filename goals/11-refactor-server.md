# Goal 11: Refactor — split `ralphman/server.py` into smaller modules

## Context

`ralphman/server.py` is ~1800 lines and has grown into a monolith: HTTP
handler, process management, scheduler wiring, board API helpers, SSE
plumbing, settings helpers, and chat helpers all live in one file. The
existing section banners (index rendering, paths, feeder process
management, scheduler, board API helpers, loop settings helpers, chat
helpers) already mark the natural seams.

This goal is a pure cleanup refactor: split `server.py` into smaller,
focused modules along those seams. No behaviour changes. This goal runs
last so it covers everything the earlier goals added to the server.

## Hard constraints

- Do NOT modify `ralph_feeder.py` or the `goals/` folder contents.
- Pure refactor: no behaviour changes, no new features, no API changes.
  The HTTP surface, CLI (`python server.py --host ... --port ...`), and
  every public function name must keep working.
- Dependency-free: Python stdlib only.
- All existing tests must pass unchanged (modulo import paths in tests).
- Keep both import styles working where they exist today: the server
  runs with `ralphman/` itself on sys.path (`import board`,
  `import events`, ...), and tests import via `from ralphman import ...`.

## What to do

### 1. Split along the existing section banners

Suggested target layout (names are suggestions; document any deviation):

- `ralphman/paths.py` — the paths section: `configure()`, all path
  constants and resolvers, `instance_suffix` handling.
- `ralphman/processes.py` — feeder process management: pid file
  helpers, `feeder_start`/`feeder_stop`/`feeder_running`,
  `stop_loop`/`loop_running`, `stop_feeder_and_loop`, `shutdown_all`.
- `ralphman/scheduler_service.py` (or similar) — the scheduler wiring:
  `_build_loop_settings`, `_run_card_loop`, `get_scheduler`,
  `scheduler_status`/`scheduler_start`/`scheduler_stop`/
  `scheduler_stop_current`.
- `ralphman/board_api.py` — board API helpers: card CRUD wrappers,
  movement, history, the card-event poller, goal-DB text/event readers.
- `ralphman/sse.py` — the SSE machinery: channel validation,
  subscribe/unsubscribe, the poller lifecycle if it stays server-side,
  and the `_serve_sse` handler body (the handler method can remain on
  the handler class and delegate).
- `ralphman/chat_api.py` — chat helpers: chat store access, message
  send/stop, chat listing.
- `ralphman/index_render.py` — index rendering (skeleton + partials).
- `ralphman/server.py` — keeps `RalphManHandler` (routing in
  `do_GET`/`do_POST`/`do_PUT`/`do_DELETE`, static file serving), the
  settings helpers, and `main()`. The handler becomes a thin router that
  delegates to the new modules.

### 2. Rules for the split

- Move code, do not rewrite it. Renames are limited to what the module
  boundary forces; keep function signatures identical.
- Shared state (module-level globals like the stores, `sse_shutdown`,
  the poller state) must move to exactly one owner module; other modules
  import it. No duplicated state, no circular imports — if a cycle
  appears, break it by moving the shared piece down a layer.
- `server.py` may re-export moved names for backwards compatibility if
  tests or other modules import them from `server`; prefer updating the
  importers instead, and only re-export where genuinely needed.
- Keep the section-banner comments as module docstrings in the new
  files.

### 3. Tests

- All existing tests must pass unchanged (modulo import paths).
- Add a smoke test that imports every new module and asserts the public
  names exist, so a bad split fails fast.
- If any test monkeypatches a server global (e.g. `server.chat_store`),
  update the patch target to the new owner module and note it in the
  commit message.

## Definition of done

- `server.py` is under ~400 lines and contains only the handler,
  routing, settings helpers, and `main()`.
- No module exceeds ~500 lines.
- No behaviour changes: the HTTP API, CLI, and all tests behave exactly
  as before.
- All tests pass.

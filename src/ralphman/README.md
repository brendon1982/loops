# RalphMan

A dependency free web UI for managing Ralph, built on Python's built-in
`http.server`, plain HTML, CSS and JavaScript.

## Features

A side menu switches between six views:

* **Chat** - chat with the model; each chat is a SQLite database under
  `data/chats/` and turns stream live over SSE.
* **Board** - a Kanban board (backlog, to-do, wip, done, failed) backed by
  SQLite. Cards are draggable between columns and reorderable within to-do;
  backlog cards are editable (title, description, goal text) while wip/done/
  failed cards are read-only. Features group cards and track them through
  their lifecycle (draft, running, complete). The card detail panel renders the goal's events chat-style
  (collapsible tool bubbles, live SSE append) plus a movement-history tab.
  **Scheduler controls** (start/stop) drive the in-server scheduler thread,
  which pulls the lowest-position to-do card, runs the loop engine in a
  thread, and moves the card to done/failed per the loop's exit status. A
  per-card **Stop** button in the wip column cancels the running loop.
* **Settings** - view and edit the loop settings (model, base URL, provider,
  max iterations, max steps, command timeout, max output, interval, verbose)
  stored in `data/settings.json`. The loop engine re-reads the file when it
  starts, so changes made while a loop is running apply to the next loop.
* **Logs** - browse loop history from the `.ralph` folder: each run's
  config, per-iteration system prompts and the detailed JSON-L event logs,
  rendered chat-style (collapsible tool-call bubbles, distinct styling per
  event kind). The event list has a filter box that does a case-insensitive
  *contains* search over the event kind, step, command and body, and shows
  how many events match. The Logs view stays filesystem-based on purpose:
  run folders keep their real filesystem dates.
* **Events** - inspect the durable event queue and its dead-letter entries.
* **Health** - liveness reports for the server's background services
  (scheduler, coordinator, consumers) from the health bus.

## Source of truth

**SQLite is the source of truth; `.ralph/` is a derived archive.** The loop
engine (`src/ralphman/loop/`) writes its events only to the goal's SQLite database;
the log exporter (`log_exporter/`) mirrors those events into the
`.ralph/<run-id>/` filesystem tree so the Logs view keeps working and real
file dates are preserved. Never edit `.ralph/` by hand expecting the change
to stick - the databases are authoritative.

## Running

```
python src/ralphman/server.py            # serves http://127.0.0.1:8000
python src/ralphman/server.py --port 9000
python src/ralphman/server.py --instance beta            # suffixed board/chat/settings files + server log
python src/ralphman/server.py --instance smoke --data-dir "%TEMP%\ralphman-smoke"
```

### Manual smoke tests

Ad-hoc end-to-end checks should not write into the real `data/` folder.
Either:

* pass `--data-dir <temp dir>` (optionally with `--instance <name>`) so all
  runtime files land in a throwaway directory, or
* use a throwaway instance name and delete the leftovers afterwards:
  `data/board-<instance>.db`, `data/chats-<instance>.db`,
  `data/settings-<instance>.json`, `data/server-<instance>.log`, and
  the `data/chats/chat-*.db` files created for its chats.
  (Goal databases under `data/goals/` are deliberately NOT
  instance-suffixed — card ids are globally unique — so delete only the
  `goal-<card_id>.db` files its cards created. `server.lock`/
  `server.pid` and the `.ralph/` tree are shared per data dir.)

The automated test suite already redirects everything into temp dirs via
`server.configure(root=..., data_dir=...)` and never touches `data/`.

## Layout

* `server.py` - HTTP server + JSON router; delegates to the focused
  modules below.
* `server_support/` - the HTTP handler (`server_handler`), static-file
  helpers and index rendering; `server.py` re-exports the handler and
  server classes.
* `static/index.html` - single page application markup (assembled from
  the partials in `static/partials/`).
* `static/js/` - front-end modules: `api.js` (API client), `nav.js`
  (side menu), `chat*.js` (chat view), `board*.js` (board view),
  `settings.js` (settings view), `runs.js` (loop history),
  `events.js` / `events-view.js` (SSE stream and events view),
  `health-view.js`, `main.js` (wiring/bootstrap).
* `settings/` - loop settings storage, validation and defaults;
  settings live in `data/settings.json`.
* `board/` / `board.py` / `board_api/` - the card catalogue store,
  features, links and the board HTTP routes.
* `migrations/` - all SQLite schema migrations (see below).
* `scheduler/` / `scheduler_service/` - the in-server scheduler thread
  and its lifecycle controls.
* `coordinator/` - the feature lifecycle coordinator: eligibility
  promotion, needs-attention flag refresh, and the watch sweep.
* `consumers/` - the durable-queue consumers that drive the watch
  dispatcher and the chat turn, plus their liveness watchdog.
* `chat_api/` / `chat_engine/` - the chat view's HTTP surface and
  engine; the turn consumer lives in `consumers/chat.py`.
* `chat_support/` - the turn manager (`turns`) and the chat
  auto-classifier (`chat_classifier`).
* `events/` / `events_log/` - the in-memory SSE bus (with its read
  API and the canonical log-event wire model) and the durable event
  queue.
* `health/` / `health_api.py` - the health bus and its endpoint.
* `log_exporter/` - mirrors goal-DB events into the `.ralph/` tree.
* `paths.py` - workspace/data path constants, lazy stores and
  `configure()`.
* `static/css/` - stylesheets: `base.css`, `layout.css`, `chat.css`,
  `board.css`, `runs.css`, and friends.
* `tests/` - behavior-based client tests with a DSL harness
  (`harness.js`); run with `node tests/run-all.js`. Python tests live
  alongside them (`test_*.py`).
* `data/` - all runtime data: `settings.json`, `board.db`, `chats.db`,
  per-chat databases in `data/chats/` and per-card goal databases in
  `data/goals/`. Created automatically when the server runs.

## Schema migrations

All SQLite schema changes go through the migrations package in
`migrations/` — never hand-rolled DDL. The package contains:

* `migrations/core.py` — the core migration mechanism (the `migration`
  decorator, `Schema`, `register`). This was `migrations.py` before the
  package refactor; `migrations/__init__.py` re-exports its public API,
  so `from ralphman import migrations` keeps working.
* `migrations/helpers.py` — `connect` and the schema-change helpers
  (`add_column`, `drop_column`, `rename_table`, `rename_column`,
  `create_index`, `rebuild_table`). `core.py` and `helpers.py` were
  split out of the former `migrations/registry.py` monolith.
* `migrations/chat_migrations.py` — the chat schemas.
* `migrations/board_migrations.py` — the board and goal schemas.

Importing the package registers the schemas as four schemas:

* `"chats"` (`data/chats.db`) and `"chat-messages"`
  (`data/chats/chat-<id>.db`) — the chat view.
* `"board"` (`data/board.db`) — the card catalogue and card movement
  history.
* `"goal"` (`data/goals/goal-<id>.db`) — one database per board card:
  goal text, iterations, the event stream and the exporter high-water mark.

The rules (full detail in the `migrations/core.py` module docstring):

* Migrations are linear, forward-only and **append-only**: never edit a
  shipped migration — fix a bad one by appending a new migration.
* To add one: append a `Migration` with the next version number to the
  relevant schema, use the module's schema-change helpers
  (`add_column`, `drop_column`, `rename_table`, `rename_column`,
  `create_index`, `rebuild_table`), and add a step-up test.
* Fresh databases run all migrations from 0; there is no schema
  snapshot.

Run the migration tests with:

```
python -m unittest discover -s ralphman/tests -t tests -p "test_migrations*.py"
```

## API

| Method | Path                 | Purpose                          |
|--------|----------------------|----------------------------------|
| GET    | /api/board           | All cards grouped by column      |
| POST   | /api/board/cards     | Create a card (backlog) + goal DB |
| GET    | /api/board/cards/<id> | Read a card                     |
| PUT    | /api/board/cards/<id> | Edit a card                     |
| DELETE | /api/board/cards/<id> | Delete a card                   |
| POST   | /api/board/cards/<id>/move | Change column and/or position |
| POST   | /api/board/cards/<id>/stop | Stop the running loop -> failed |
| GET    | /api/board/cards/<id>/events | Event stream from the goal DB (paged) |
| GET    | /api/board/cards/<id>/history | Card movement history |
| GET    | /api/board/history   | Board-wide movement history (paged) |
| GET    | /api/board/features  | List features                    |
| GET    | /api/board/features/<id> | Read a feature (+ history)        |
| PUT    | /api/board/features/<id> | Edit a feature             |
| DELETE | /api/board/features/<id> | Delete a feature          |
| GET    | /api/settings        | Current loop settings            |
| POST   | /api/settings        | Validate and save loop settings  |
| GET    | /api/runs            | List loop history runs (.ralph)  |
| GET    | /api/runs/<id>       | Run config + iteration numbers   |
| GET    | /api/runs/<id>/iterations/<n> | Iteration events + system prompt |
| GET    | /api/chats           | List chats                       |
| POST   | /api/chats           | Create a chat                    |
| GET    | /api/chats/<id>      | Chat messages                    |
| DELETE | /api/chats/<id>      | Delete a chat                    |
| POST   | /api/chats/<id>/messages | Send a message (turn runs async) |
| POST   | /api/chats/<id>/stop | Cancel the running turn          |
| GET    | /api/events/queue    | Durable event queue contents     |
| GET    | /api/events/dead-letter | Dead-letter entries           |
| GET    | /api/health          | Health-bus snapshot              |
| GET    | /api/scheduler/status | Scheduler running? current card? |
| POST   | /api/scheduler/start | Start the scheduler thread       |
| DELETE | /api/scheduler/stop  | Stop the scheduler thread        |
| POST   | /api/coordinator/start | Start the coordinator         |
| DELETE | /api/coordinator/stop | Stop the coordinator           |
| POST   | /api/system/start    | Start scheduler + coordinator + consumers |
| DELETE | /api/system/stop     | Stop the whole background system |

SSE (`GET /api/events`) serves the chat stream (`?chatId=<id>`), chat-list
events (`?channel=chats`), and board-scoped channels (`?channel=board` /
`?channel=card-<id>` / `?channel=feature-<id>`) for live card moves,
scheduler status, goal events and feature status-transition events.
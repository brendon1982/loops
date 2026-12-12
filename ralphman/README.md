# RalphMan

A dependency free web UI for managing Ralph, built on Python's built-in
`http.server`, plain HTML, CSS and JavaScript.

## Features

A side menu switches between six views:

* **Goals** - list, create, view, edit, rename and delete the files in
  the `goals` folder (sibling of this `ralphman` folder).
* **Chat** - chat with the model; each chat is a SQLite database under
  `data/chats/` and turns stream live over SSE.
* **Board** - a Kanban board (backlog, to-do, wip, done, failed) backed by
  SQLite. Cards are draggable between columns and reorderable within to-do;
  backlog cards are editable (title, description, goal text) while wip/done/
  failed cards are read-only. The card detail panel renders the goal's
  events chat-style (collapsible tool bubbles, live SSE append) plus a
  movement-history tab. **Scheduler controls** (start/stop) drive the
  in-server scheduler thread, which pulls the lowest-position to-do card,
  runs the loop engine in a thread, and moves the card to done/failed per
  the loop's exit status. A per-card **Stop** button in the wip column
  cancels the running loop.
* **Feeder** - start and stop the Ralph Feeder (`ralph_feeder.py`) and
  tail its output live in the browser.
* **Settings** - view and edit the loop settings (model, base URL, max
  iterations, max steps, command timeout, max output, interval, verbose)
  stored in `data/settings.json`. The feeder re-reads the file before every
  loop, so changes made while a loop is running apply to the next loop.
* **Logs** - browse Ralph loop history from the `.ralph` folder: each run's
  config, per-iteration system prompts and the detailed JSON-L event logs,
  rendered chat-style (collapsible tool-call bubbles, distinct styling per
  event kind). The event list has a filter box that does a case-insensitive
  *contains* search over the event kind, step, command and body, and shows
  how many events match. The Logs view stays filesystem-based on purpose:
  run folders keep their real filesystem dates.

## Source of truth

**SQLite is the source of truth; `.ralph/` is a derived archive.** The loop
engine (`ralphman/loop/`) writes its events only to the goal's SQLite database;
the log exporter (`log_exporter.py`) mirrors those events into the
`.ralph/<run-id>/` filesystem tree so the Logs view keeps working and real
file dates are preserved. Never edit `.ralph/` by hand expecting the change
to stick - the databases are authoritative.

**Frozen disaster-recovery path:** the `ralph/` package, `ralph_feeder.py`
and the `goals/` folder are deliberately untouched by the board/scheduler
work. They remain a working manual loop path: if the server-side stack ever
breaks, you can still run loops by hand (`ralph.cmd`) or via the feeder.

## Running

```
cd ralphman
python server.py            # serves http://127.0.0.1:8000
python server.py --port 9000
python server.py --instance beta            # suffixed pid/log/settings/chat files
python server.py --instance smoke --data-dir "%TEMP%\ralphman-smoke"
```

Or use the launchers: `ralphman.cmd` (Windows) / `ralphman.sh` (Unix).

### Manual smoke tests

Ad-hoc end-to-end checks should not write into the real `data/` folder.
Either:

* pass `--data-dir <temp dir>` (optionally with `--instance <name>`) so all
  runtime files land in a throwaway directory, or
* use a throwaway instance name and delete the leftovers afterwards:
  `data/chats-<instance>.db`, `data/chats-<instance>.log`,
  `data/chats-<instance>.pid`, `data/loop-<instance>.pid`,
  `data/settings-<instance>.json` and the `data/chats/chat-*.db` files
  created for its chats.

The automated test suite already redirects everything into temp dirs via
`server.configure(root=..., data_dir=...)` and never touches `data/`.

## Layout

* `server.py` - HTTP server + JSON API + feeder process management.
* `static/index.html` - single page application markup.
* `static/js/` - front-end modules: `api.js` (API client), `nav.js`
  (side menu), `goals.js`, `chat.js` (chat view), `board.js` (board view),
  `feeder.js`, `runs.js` (loop history), `settings.js` (settings view),
  `events.js` (shared SSE stream), `confirm.js` (in-app confirmation),
  `main.js` (wiring/bootstrap).
* `settings.py` - loop settings storage, validation and flag builder;
  settings live in `data/settings.json`.
* `board.py` / `board_migrations.py` - board store and its schemas.
* `scheduler.py` - the in-server scheduler thread.
* `log_exporter.py` - mirrors goal-DB events into the `.ralph/` tree.
* `static/css/` - stylesheets: `base.css`, `layout.css`, `chat.css`,
  `board.css`, `runs.css`, and friends.
* `tests/` - behavior-based client tests with a DSL harness
  (`harness.js`); run with `node tests/run-all.js`. Python tests live
  alongside them (`test_*.py`).
* `data/` - all runtime data: `settings.json`, `feeder.log`, `feeder.pid`,
  `loop.pid`, `board.db`, `chats.db`, per-chat databases in `data/chats/`
  and per-card goal databases in `data/goals/`. Created automatically when
  the server or feeder runs.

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
python -m unittest ralphman.tests.test_migrations -v
```

## API

| Method | Path                 | Purpose                          |
|--------|----------------------|----------------------------------|
| GET    | /api/goals           | List goal files                  |
| GET    | /api/goals/<name>    | Read one goal file               |
| POST   | /api/goals           | Create a goal file               |
| PUT    | /api/goals/<name>    | Save or rename a goal file       |
| DELETE | /api/goals/<name>    | Delete a goal file               |
| GET    | /api/feeder/status   | Is the feeder running?           |
| POST   | /api/feeder/start    | Start the feeder                 |
| DELETE | /api/feeder/stop     | Stop the feeder                  |
| GET    | /api/feeder/log      | Tail the feeder log (?offset=N)  |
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
| GET    | /api/scheduler/status | Scheduler running? current card? |
| POST   | /api/scheduler/start | Start the scheduler thread       |
| DELETE | /api/scheduler/stop  | Stop the scheduler thread        |

SSE (`GET /api/events`) serves both the chat stream (`?chatId=<id>`) and
board-scoped channels (`?channel=board` / `?channel=card-<id>`) for live
card moves, scheduler status and goal events.

# RalphMan

A dependency free web UI for managing Ralph, built on Python's built-in
`http.server`, plain HTML, CSS and JavaScript.

## Features

A side menu switches between four views:

* **Goals** - list, create, view, edit, rename and delete the files in
  the `goals` folder (sibling of this `ralphman` folder).
* **Feeder** - start and stop the Ralph Feeder (`ralph_feeder.py`) and
  tail its output live in the browser.
* **Settings** - view and edit the loop settings (model, base URL, max
  iterations, max steps, command timeout, max output, interval, verbose)
  stored in `data/settings.json`. The feeder re-reads the file before every
  loop, so changes made while a loop is running apply to the next loop.
* **Logs** - browse Ralph loop history from the `.ralph` folder: each run's
  config, per-iteration system prompts and the detailed JSON-L event logs.
  The event list has a filter box that does a case-insensitive *contains*
  search over the event kind, step, command and body, and shows how many
  events match.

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
  (side menu), `goals.js`, `feeder.js`, `runs.js` (loop history),
  `settings.js` (settings view),
  `main.js` (wiring/bootstrap).
* `settings.py` - loop settings storage, validation and flag builder;
  settings live in `data/settings.json`.
* `static/css/` - stylesheets: `base.css`, `layout.css`, `components.css`.
* `tests/` - behavior-based client tests with a DSL harness
  (`harness.js`); run with `node tests/run-all.js`.
* `data/` - all runtime data: `settings.json`, `feeder.log`, `feeder.pid`,
  `loop.pid`, `chats.db` and per-chat databases in `data/chats/`.
  Created automatically when the server or feeder runs.

## Schema migrations

All SQLite schema changes go through the migrations utility in
`migrations.py` — never hand-rolled DDL. The actual migrations live in
`chat_migrations.py`, registered as two schemas: `"chats"`
(`data/chats.db`) and `"chat-messages"` (`data/chats/chat-<id>.db`).

The rules (full detail in the `migrations.py` module docstring):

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

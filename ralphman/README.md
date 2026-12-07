# RalphMan

A dependency free web UI for managing Ralph, built on Python's built-in
`http.server`, plain HTML, CSS and JavaScript.

## Features

* **Goals CRUD** - list, create, view, edit, rename and delete the files in
  the `goals` folder (sibling of this `ralphman` folder).
* **Feeder control** - start and stop the Ralph Feeder (`ralph_feeder.py`).
* **Live logs** - tail the feeder's output in the browser.

## Running

```
cd ralphman
python server.py            # serves http://127.0.0.1:8000
python server.py --port 9000
```

Or use the launchers: `ralphman.cmd` (Windows) / `ralphman.sh` (Unix).

## Layout

* `server.py` - HTTP server + JSON API + feeder process management.
* `static/index.html` - single page application markup.
* `static/style.css` - styling.
* `static/app.js` - front-end logic (fetch-based API client).
* `feeder.log` / `feeder.pid` - runtime files created when the feeder runs.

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

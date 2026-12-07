# Progress

## State

RalphMan implemented and verified in a temporary folder:

* `ralphman/` created with `server.py` (http.server + JSON API + feeder
  process management), `static/index.html`, `static/style.css`,
  `static/app.js` (single page app), `README.md`, and `ralphman.cmd`/
  `ralphman.sh` launchers.
* Tested in `/tmp/ralphman_test` (copy of ralphman + ralph_feeder.py):
  - Goals CRUD: create, read, update, rename, delete all work; invalid
    names (e.g. `../evil.md`) rejected; 404s for missing files.
  - Static serving: index.html, app.js, style.css served; path traversal
    blocked (404).
  - Feeder: start/stop via API works, status reflects running state,
    duplicate start rejected, log tail returns feeder output.
  - Test server and temp folder cleaned up afterwards.

## Next

Commit the ralphman folder and updated PROGRESS.md.

# Progress

## Iteration 1 — COMPLETE

Removed the "Current Loop" feature from UI and server.

### Done
- Deleted `static/js/current-loop.js`, `static/css/current-loop.css`,
  `static/partials/view-current-loop.html`, `tests/current-loop.test.js`.
- `server.py`: removed `current_loop()`, `_read_text_file()` (only caller was
  `current_loop`), the `/api/current-loop` route, and the `GOAL_FILE` /
  `PROGRESS_FILE` globals + their `configure()` handling.
- UI: stripped references from `nav.html`, `head.html`, `foot.html`,
  `index.html`, `api.js`, `main.js`, `nav.js`.
- Tests: updated `load.js` (script list + `__exports` line), `main.test.js`
  (fetch fixture), `nav.test.js`, `settings.test.js` (views maps),
  `css.test.js` (view count 6→5), `test_server.py` and
  `test_chat_endpoints.py` (`_PATH_ATTRS` + GOAL/PROGRESS assertions).
- README.md: removed Current Loop view bullet, js file mention, and API row.

### Verification
- `grep -rn "current-loop|currentLoop|current_loop|Current Loop" ralphman/`
  (excluding data/__pycache__): zero hits.
- Python: `python -m unittest discover -s tests` — 153 tests, OK.
- JS: `node tests/run-all.js` — 10/10 files, 18 passed, 0 failed.
- Smoke: server on port 8765 (throwaway data dir) — index 200,
  `/api/current-loop` 404, goals/settings/feeder/runs/chats all 200,
  no "Current Loop" in served HTML.

All acceptance criteria met. Committed.

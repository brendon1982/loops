# Progress

## Iteration 1 — COMPLETE

- `ralphman/static/css/base.css`: added `display: flex; flex-direction: column; height: 100vh;` to `body`.
- `ralphman/static/css/layout.css`: replaced `.app { height: calc(100vh - 56px); }` with `flex: 1; min-height: 0;`.
- Verified no `calc(100vh` remains in any CSS/JS/HTML file (only a stale log file `ralphman/data/feeder.log` mentions it).
- Verified `main { overflow-y: auto }` and panel `min-height: 0` rules unchanged and still correct under the new flex column layout.
- No JS changes needed; no tests depend on the old layout math.
- `cd ralphman && node tests/run-all.js` → 9/9 test files passed.
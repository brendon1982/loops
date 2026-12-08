# Progress

## Fix: double-boxed Config panel in Logs view run detail

- Inspected `ralphman/static/partials/view-logs.html` and `ralphman/static/css/runs.css`.
- Root cause confirmed: `.run-config` class was on both the wrapper `<div>` and the inner `<pre>`, so the bordered/monospace/scrollable panel styling applied twice.
- Fix: renamed the wrapper div's class to `run-config-section` (no CSS rule targets it, so it is a plain layout container). The `<pre id="run-config" class="run-config">` keeps the panel styling.
- Verified JS/tests only reference the `run-config` id, not the wrapper class.
- Ran `node tests/run-all.js` in `ralphman/`: 10/10 test files passed.

Acceptance criteria:
- Only the `<pre>` carries the bordered/monospace panel styling. ✔
- "Config" heading renders in the normal UI font, outside the scrollable code box. ✔
- Config content remains scrollable (`max-height: 40vh; overflow-y: auto` still on `.run-config` for the `<pre>`). ✔
# Progress

## State

Goal achieved. RalphMan now browses Ralph loop history and meets all
acceptance criteria.

Changes this iteration:
* **Loop history feature**
  * `server.py`: new `.ralph` helpers (`list_runs`, `read_run`,
    `read_run_iteration`) and API routes `GET /api/runs`,
    `GET /api/runs/<id>`, `GET /api/runs/<id>/iterations/<n>` with
    run-id/iteration validation.
  * `static/js/runs.js`: Logs view - run list (newest first, formatted
    timestamps, iteration counts), run config panel, iteration list,
    per-iteration event rendering (assistant/tool_result/iteration_start)
    and system prompt display.
* **Side menu** (`static/js/nav.js` + new `index.html`): Goals / Feeder /
  Logs views with active-state highlighting.
* **Client code restructured** out of three giant files:
  * `static/js/`: `api.js`, `nav.js`, `goals.js`, `feeder.js`, `runs.js`,
    `main.js` (each module is a factory taking `{api, el}` deps).
  * `static/css/`: `base.css`, `layout.css`, `components.css`.
  * Old `app.js` / `style.css` removed.
* **Behavior-based tests with a rich DSL harness** (`ralphman/tests/`):
  * `harness.js`: describe/it/before/afterEach hooks, expect matchers
    (toBe, toEqual, toContain, toThrow, toRejectWith...), fake DOM
    (`buildDom` parses the real index.html), fake fetch (`installFetch`),
    `flush()` helper.
  * `nav.test.js` (4), `goals.test.js` (8), `feeder.test.js` (6),
    `runs.test.js` (8) - all behavior-based, driven through clicks and
    fake API responses.
  * `run-all.js`: runs every `*.test.js`; exit code 1 on failure.
* README.md and ralphman/README.md updated (side menu, logs feature,
  new layout, tests, new API routes).

Verification (all run this iteration):
* `node ralphman/tests/run-all.js` -> 26/26 tests pass, 4/4 files pass.
* Server smoke test on port 8766: `/`, `/js/main.js`, `/css/*.css` all 200;
  `/api/runs`, `/api/runs/<id>`, `/api/runs/<id>/iterations/2` return real
  data from `.ralph`; unknown run returns 404 JSON error.

## Next

None - goal achieved.

# Progress

## COMPLETE

The registration convention is implemented and the full test suite passes
(`python run_tests.py` from the workspace root: 45 passed, 0 failed,
12/12 test files).

## What was done

- `static/js/registry.js` (new): tiny `registerView(name, factory, meta)` +
  `getViewRegistry()`; loaded in `foot.html` before the modules and in
  `tests/load.js`.
- All six view modules (goals, chat, board, feeder, runs, settings) resolve
  their own elements via `byId()` (helper in `dom.js`) at construction time
  and call `registerView` with `viewId`, `refresh`, `onShow`, and `intervals`
  metadata.
- `main.js` is 72 lines: shared services (api/stream/confirm), iterate
  registry (construct, wire, nav, initial refresh, intervals), nav setup,
  pagehide. No per-view `getElementById` (the single remaining call is a
  generic loop over registry entries) and no per-view branches.
- `nav.js` derives its VIEWS list from the registry (with `deps.views`
  override for tests); API unchanged.
- `tests/harness.js`: fixed the `querySelectorAll` walk (`walk(root, 0)`,
  removed the broken depth guard) — this cleared the confirm/nav/settings
  failures.
- `tests/main.test.js` rewritten per GOAL.md: boot test, no per-view
  getElementById in main.js, all six views registered with viewId/refresh,
  interval registration (ms + whenActive), nav switching triggers the right
  onShow refreshes, and a dummy-view regression test proving a new view
  registered at runtime appears in nav and wires correctly.
- `tests/settings.test.js`: fixed the views map key (`runs` → `logs`, the
  registered view name) — this was the last failing test.

## Definition of done — verified

- main.js contains no per-view getElementById calls and no per-view
  construction/wire/refresh branches; it iterates registrations. ✓
- Each view module resolves its own elements. ✓
- Adding a view requires one module file, one partial, one nav button, one
  registration call — proven by the dummy-view test. ✓
- Full test suite passes (`python run_tests.py`). ✓
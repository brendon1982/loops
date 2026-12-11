# Goal: View registration convention — shrink main.js and decentralise the el map

`main.js` is the composition root and has grown into a god-object: an
`el` map of ~150 `document.getElementById` calls covering every view's
elements, plus explicit construction, wiring, refresh, and interval
setup for all six view modules. Adding a view means touching
`main.js` in four places (el entries, module construction, wire call,
refresh/interval calls) — six touch points in total across files. For
agents writing new views, that's a lot of places to miss one.

This goal introduces a registration convention so a new view is one
new file + one partial + one nav button, and moves each module's
element-id resolution into the module itself.

## What to build

1. **A registration mechanism.** Each view module declares itself
   instead of `main.js` knowing every module by name. Suggested shape
   (adapt as needed, but keep it this small): each module file calls
   `registerView(name, factory, meta)` where `meta` carries what
   `main.js` currently special-cases — e.g. `onShow` behaviour (which
   views refresh when navigated to) and any periodic-refresh interval.
   The registry itself can live in `dom.js` or a tiny new
   `registry.js` — your call, but it must be loaded before the modules
   in `foot.html`.

2. **Move element-id resolution into each module.** Each module
   resolves its own elements (at wire time or construction time —
   pick one and be consistent) instead of receiving them via the
   shared `el` map. The shared `deps` bag keeps `api`, `stream`, and
   `confirm`; `el` shrinks to whatever is genuinely shared (probably
   nothing — check). `main.js` should end up with no per-view element
   ids at all.

3. **Shrink `main.js` to:** build shared services (`api`, `stream`,
   `confirm-dialog`), iterate the registrations (construct, wire,
   initial refresh, start intervals per `meta`), set up nav, and the
   `pagehide` handler. The nav `onShow` special-casing (settings/chat/
   board refresh on navigate) becomes registration metadata, not
   `main.js` branches.

4. **Keep the public behaviour identical.** Same boot sequence, same
   intervals (goals 5s, feeder status 3s, feeder log 2s, runs 10s when
   logs view active, board system status 5s when board view active),
   same deep-link handling, same `pagehide` stream close. The order of
   module construction may change if registrations dictate it — verify
   nothing depends on construction order (e.g. a module reading
   another's state at construction time).

5. **Tests.** `main.test.js` already boots the app against the fake
   DOM — extend it to assert the new registration path works: all six
   views construct and wire, nav switching still triggers the right
   refreshes, and the intervals are registered. Add a test that a
   *new* dummy view registered at runtime appears in nav and wires
   correctly (this is the regression test for "adding a view is one
   file"). **You are explicitly allowed and expected to extend
   `harness.js`** if the fake DOM lacks a behaviour these tests need;
   keep harness changes minimal and in its existing style.

## Constraints

- No behaviour change for users: identical boot, identical intervals,
  identical nav behaviour.
- Keep the registry tiny — a plain array/object and a loop. No
  lifecycle framework, no dependency injection container, no
  observability.
- `nav.js` keeps its current API (`show`, `active`, `isActive`,
  `wire`, `viewFromHash`); it is not a view module and does not
  register.
- The JS suite must pass, including the extended `main.test.js`.

## Definition of done

- `main.js` contains no per-view `getElementById` calls and no
  per-view construction/wire/refresh branches; it iterates
  registrations.
- Each view module resolves its own elements.
- Adding a view requires: one new module file, one partial, one nav
  button, one registration call — and the dummy-view test proves it.
- Full test suite passes (`python run_tests.py`).

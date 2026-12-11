# Goal: dom.js — a tiny DOM helper layer for the client

The client (`ralphman/static/js/`) is dependency-free by design: plain
browser scripts, no build step, no libraries. Every view module
hand-rolls element construction (`document.createElement` + property
assignment + `appendChild`) and every list render is a full
`innerHTML = ""` + rebuild. As the UI grows, that boilerplate is the
main tax on new views, and the full-rebuild pattern throws away node
identity (scroll position, hover, in-flight drag) on every render.

This goal adds a small helper module that makes the common case easy
and consistent, so future modules (and the agents writing them) have
one shape to copy. It is deliberately NOT a framework: no reactivity,
no virtual DOM, no spec beyond the function signatures below.

## What to build

1. **A new file `ralphman/static/js/dom.js`**, loaded in
   `partials/foot.html` *before* every module that will use it (first
   script tag after `api.js` is fine — it has no dependencies of its
   own). It exposes a small set of globals (the codebase uses plain
   scripts with global factory functions, not ES modules — follow that
   convention):

   - `h(tag, props, ...children)` — create an element. `props` is an
     optional object supporting at least: `class` (string), `text`
     (string, set as textContent), `hidden` (boolean), `dataset`
     (object of key/value pairs), any other key set as a property on
     the element (so `draggable`, `type`, `disabled`, `value` just
     work), and `on` (object of event-name → handler, wired with
     `addEventListener`). Children may be nodes or strings (strings
     become text nodes). Return the element.
   - `renderList(container, items, keyFn, buildItem)` — keyed list
     rendering. Reconciles `container`'s children against `items` by
     key: reuse existing nodes whose key matches (updating them via
     `buildItem`'s update path or re-calling it — see the design note
     below), append new ones, remove stale ones, and preserve order.
     Keys are strings; `keyFn(item)` returns the key. Items without a
     stable key must not be passed to this function.
   - `clear(container)` — remove all children (the `innerHTML = ""`
     replacement where a full wipe is genuinely wanted).
   - Keep the surface at these four functions. No `text()`, no
     `on()` shorthand, no fragment helper unless a real call site in
     this codebase needs it — add only what the migration goals use.

2. **Design note for `renderList` (pin this down in the goal
   implementation, document it in a comment):** the simplest correct
   contract is `buildItem(item)` returns `{ key, node, update(item) }`
   where `update` mutates an existing node in place; on first render
   `buildItem` is called, on subsequent renders `update` is called for
   reused nodes. If that proves awkward for the board's call sites, an
   alternative is `buildItem(item)` always rebuilding and `renderList`
   only deciding *whether* to rebuild (rebuild when the item's
   serialized form changed) — but prefer the update contract, since
   the whole point is preserving node identity. Whatever you choose,
   document it at the top of `dom.js` so later goals follow it.

3. **Tests.** Add `ralphman/tests/dom.test.js` using the existing
   harness (`describe`/`it`/`expect`, `buildDom`, `run`). Cover at
   least: `h()` with class/text/hidden/dataset/on/property props and
   mixed node+string children; `renderList` first render, reuse on
   second render (node identity preserved — assert the same node
   object is still in the container), append, remove, reorder, and
   empty-list handling. The fake DOM in `harness.js` supports most of
   this already; **you are explicitly allowed and expected to extend
   `harness.js`** if a DOM behaviour the helpers rely on is missing or
   wrong (e.g. node identity across reordering). Keep harness changes
   minimal and in the harness's existing style.

## Constraints

- No dependencies, no build step, no ES modules — plain script with
  globals, matching the existing client convention.
- Hard size cap: `dom.js` stays under ~150 lines including comments.
  If it grows past that, the API is wrong — cut surface, don't grow.
- No reactivity, no diffing beyond keyed list reconciliation, no
  templating language.
- This goal changes **no existing behaviour**: no existing module is
  migrated in this goal. It only adds the toolkit and its tests.
- The JS suite (`node ralphman/tests/run-all.js`, via
  `python run_tests.py js`) must pass, including the new
  `dom.test.js`.

## Definition of done

- `ralphman/static/js/dom.js` exists with `h`, `renderList`, `clear`
  (and only what a real call site forced you to add).
- `foot.html` loads it before the modules.
- `ralphman/tests/dom.test.js` exists and passes; any `harness.js`
  extensions are in the harness's style.
- Full test suite passes (`python run_tests.py`).

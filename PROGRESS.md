# Progress — Goal H4: multi-container renderList variant

## Status: COMPLETE

## What was done

1. **Design decision** (documented as a comment above `renderListInto`
   in `ralphman/static/js/dom.js`): chose a new `renderListInto` variant
   over a `containerOf` option on `renderList`. Rationale: the pool
   semantics differ (single-container pool = one container's children vs.
   union of several containers' children); threading pool-collection and
   placement through the hot loop for the single-container case would
   complicate the untouched API. Both functions share the same small
   contract (`_domKey`/`_domData`/`_domUpdate` stamps + anchor rule).
   Anchor-ordering semantics spelled out: items reconciled in given
   order; each node placed before `anchor.nextSibling` (the node after
   the previously placed node in ITS container); callers pass items
   grouped by container in container order; at a group boundary the
   anchor is the last child of the previous container so the node is
   appended to the new one; cross-container moves detach via
   insertBefore, preserving node identity.

2. **Implementation** (`dom.js`): added `renderListInto(containers,
   items, keyFn, buildItem, containerOf)`. Update-argument contract:
   existing entries are updated with `update(...(item.args || [item]))`
   so board.js's `update(feature, column)` signature is preserved.
   Single-container `renderList` untouched.

3. **Adoption** (`board.js` `renderBoard`): the ~40-line hand-rolled
   reconcile (pool Map, stamps, anchor loop, stale removal) replaced by
   one `renderListInto` call; items carry `args: [feature, column]`.
   `renderSystem()` call unchanged.

4. **Tests**:
   - `dom.test.js`: new `renderListInto()` describe block — placement
     per container, cross-container move keeping node identity, stale
     removal from the right container, anchor ordering within each
     container, update-not-rebuild path, `containerOf` returning null,
     empty item list, args-spread update, item-as-arg update.
   - `load.js`: exports `renderListInto`.
   - `board-render.test.js`: passes unchanged (29/29) — same DOM, same
     ordering, same update-vs-rebuild decisions.

## Verification

- `node run-all.js`: 17/17 JS test files pass.
- `python run_tests.py`: RESULT: PASS (js: PASS).

## Notes for future iterations

- The `args` convention is the only place `renderListInto` deviates from
  `renderList`'s update contract; if a future consumer wants a different
  update signature, prefer `args` over changing the spread behaviour.
- `goals/goal-h4-multicontainer-renderlist.md` was deleted by the feeder
  when the goal was installed; nothing to do.
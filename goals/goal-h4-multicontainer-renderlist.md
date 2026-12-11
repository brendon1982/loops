# Goal H4: Multi-container renderList variant — de-duplicate board.js's keyed reconcile

Fourth goal of the helper-adoption series (H1–H5), from
`investigations/helper-adoption-recon/` (board.md, dom.md). Needs a
design pass before implementation. Schedule after H1 so the `_domKey`
contract isn't edited mid-sweep.

## Background

`board.js` `renderBoard` (~L225-275) hand-rolls the renderList
reconcile algorithm — pool Map, `_domKey`/`_domData`/`_domUpdate`
stamps, anchor insertion, stale removal — because the five columns are
separate containers and dom.js `renderList` (~L52-84) only reconciles
one container. This is a near-duplication of the subtlest algorithm in
the codebase; keeping two copies risks drift in the anchor-ordering
logic.

## What to build

1. **Design first.** Choose between:
   - a `containerOf(item)` option on the existing `renderList` (one
     algorithm, callers supply placement), or
   - a new `renderListInto({containers, items, keyFn, buildItem,
     placeFn})` variant in dom.js.
   Write the decision (with the anchor-ordering semantics across
   containers spelled out) as a comment on the completion comment or
   in the goal's comments before implementing.

2. **Implement the chosen variant in dom.js**, keeping the existing
   single-container `renderList` behaviour and its `_domKey` contract
   intact (the variant may delegate to shared internals rather than
   copy the algorithm).

3. **Adopt in `board.js` `renderBoard`**: replace the ~40-line
   hand-rolled reconcile with the variant. The five-column placement
   (which column each goal/feature belongs in) becomes the
   `containerOf`/`placeFn` argument.

4. **Tests**:
   - dom tests for the variant: items moving between containers,
     removal of stale items, anchor ordering preserved, update path
     (`_domUpdate`) still invoked for existing keys;
   - board render tests must pass unchanged — the rendered DOM and
     ordering must be identical.

## Constraints

- The single-container `renderList` API and behaviour must not change
  for its existing consumers (chat, runs, goals, board dialogs).
- No behaviour change in `renderBoard`: same DOM, same ordering, same
  update-vs-rebuild decisions.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- board.js's hand-rolled reconcile is gone, replaced by a tested
  dom.js variant; the single-container renderList is untouched for its
  consumers; the suite is green.
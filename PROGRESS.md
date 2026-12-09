# Progress

## Goal
Extract the collapsible tool bubble from chat.js and runs.js into a shared
`<tool-bubble>` web component.

## Status: COMPLETE

All work is done and verified:

- `ralphman/static/js/tool-bubble.js` defines `<tool-bubble>` (shadow DOM,
  summary button + hidden `<pre>`, `summary`/`detail`/`expanded` properties,
  `toggle` event, `::part` hooks) and is loaded via foot.html.
- `buildCollapsibleBubble()` removed from chat.js; `buildCollapsible()`
  removed from runs.js; both use the element.
- Shared `toolCallSummary`/`toolCallDetail` deduped into tool-bubble.js;
  view-specific `toolResultSummary` kept local to each view.
- confirm.js keydown double-fire fixed (document listener only).
- confirm.test.js assertion fixed: "pulls focus back into the modal" now
  accepts focus landing on either modal button (re-entry lands on Cancel,
  the first focusable). 16/16 pass.
- Debug scripts ralphman/tests/dbg*.js deleted.

## Verification (iteration 11)
- `node ralphman/tests/run-all.js`: 11/11 test files passed.
- `python run_tests.py`: total PASS (tests, feeder, tools, ralphman, js).

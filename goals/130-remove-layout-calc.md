# Goal

Remove brittle layout math from the RalphMan frontend: replace the
hard-coded `calc(100vh - 56px)` header height with a flex/grid layout that
adapts to the actual header size.

## Background (already investigated — do not re-investigate)

`ralphman/static/css/layout.css` defines:

```css
.app {
  display: flex;
  height: calc(100vh - 56px);
}
```

The `56px` hard-codes the rendered header height (padding + font size +
border). Any change to header content or styling silently breaks the layout.
No dependencies or build step are involved; this is a pure CSS change.

## Required changes

1. **`ralphman/static/css/layout.css`**
   - Make the page a full-height flex column: `body { display: flex;
     flex-direction: column; height: 100vh; }` (or equivalent grid with
     `grid-template-rows: auto 1fr`).
   - Change `.app` to `flex: 1; min-height: 0;` and drop the `calc()`.
   - Verify the existing `overflow-y: auto` on `main` and the panel
     `min-height: 0` rules still produce correct scrolling.
2. **No JS changes expected.** If any test or JS depends on the old layout
   math, adjust it.

## Acceptance criteria

- `cd ralphman && node tests/run-all.js` passes with all test files green.
- No `calc(100vh` remains in any CSS file.
- Layout renders correctly: header at natural height, nav and main fill the
  remaining viewport, long content scrolls inside `main` and panels rather
  than the page.

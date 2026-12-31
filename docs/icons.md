# Icons: usage and rendering rules

Icons come from the vendored Heroicons 2.2.0 sprite files in
`src/ralphman/static/svg/vendor/`. `static/js/icons.js` exposes one helper:

```js
icon("paper-airplane")                       // -> HTML string
icon("stop-circle", { size: "sm" })          // optional size class
icon("play", { variant: "solid" })           // outline is the default
```

`icon()` is a **pure string builder**: it returns trusted static SVG
markup (`<svg class="icon ..."><use href="SPRITE#ID"></use></svg>`). It
never touches the DOM and interpolates no user data, so its output is
safe under the trusted-markup innerHTML rule in `static/js/dom.js`.

## How to render an icon

There are exactly two correct patterns.

### 1. The `html:` prop (default)

```js
h("button", { type: "button", class: "danger" },
  h("span", { html: icon("stop-circle", { size: "sm" }) }), " Stop");
```

`h()` sets `html:` via `innerHTML`, so the markup becomes a real
element tree the tests and stylesheets can address.

### 2. The button innerHTML pattern (static chrome buttons)

View modules with fixed buttons in the HTML partial prepend the icon
once, guarded against re-wiring duplication:

```js
// board.js / chat.js / settings.js pattern
const [button, markup] = [el.btnStop, icon("stop")];
if (!button.querySelector(".icon")) button.innerHTML = markup + button.innerHTML;
```

The same idiom is used for live refreshes
(`el.refresh.innerHTML = icon("arrow-path") + el.refresh.innerHTML` in
`events-view.js` / `health-view.js`).

## What is NOT allowed

**Never pass `icon(...)` output as a direct `h()` child:**

```js
// BUG — renders the raw <svg> markup as visible text
h("span", {}, icon("exclamation-triangle", { size: "sm" }));
```

`h()` treats string children as text nodes
(`el.appendChild(document.createTextNode(child))`), so the markup shows
up verbatim on screen. This was a real user-visible bug on the
feature-card Stop button; the regression test lives in
`src/ralphman/tests/board-render.test.js` ("icon sites render real svg
elements, never raw markup text") and asserts that icon sites contain
a real `<svg>` element and no text node containing `<svg` or `icon-`.

If you need the icon markup and adjacent text to stay separately
addressable (so the test FakeElement's minimal parser keeps both),
keep them as **sibling children**: the icon as its own
`h("span", { html: icon(...) })` element child and the text as a
separate string child. Do not merge icon markup and text into one
innerHTML string.

## Accessibility

Icon-only buttons carry `aria-label` + `title` in the HTML partial
(the svg itself is `aria-hidden="true"` and carries no accessible
name), plus the shared `icon-only` class (`css/forms.css`) that
compacts the padding so the glyph does not sit in an oversized
square. JS-built icon-only buttons set `title` + the class via `h()`
instead. Buttons with both an icon and a visible label need neither.

## Styling

No daisyUI for icons: sizing and paint come from `css/base.css`
(`.icon`, `.icon-sm`, `.icon-lg`, `.icon-outline`, `.icon-solid`).
The sprite symbols carry `currentColor`, so icons inherit the
surrounding text color.
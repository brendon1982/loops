# Goal

Make the active view of the RalphMan website visible in the DOM and URL:
sync the view to the URL hash, mark the active nav button with
`aria-current`, and expose the current view as a data attribute on `<body>`.

## Background (already investigated — do not re-investigate)

The frontend is plain HTML/CSS/JS with no build step
(`ralphman/static/index.html`, `css/`, `js/`). The active view currently
lives only in JS memory: `ralphman/static/js/nav.js` keeps `current` in a
closure, toggles the `.hidden` class on the six `<section class="view">`
elements, and toggles an `.active` class on the nav buttons (matched via
`data-view`). An agent inspecting the DOM cannot tell which view is active,
and views are not deep-linkable.

## Required changes

1. **`ralphman/static/js/nav.js`**
   - On `show(view)`, set `location.hash` to the view name (e.g. `#chat`).
   - On page load, read `location.hash`; if it matches one of the known
     `VIEWS`, show that view, otherwise fall back to `goals`.
   - Set `aria-current="page"` on the active nav button and remove it from
     the others. Keep the `.active` class for styling.
   - Set `data-active-view="<view>"` on `<body>` whenever the view changes.
2. **`ralphman/tests/nav.test.js`**
   - Add tests: `show()` updates the hash, `data-active-view`, and
     `aria-current`; initial load with a hash selects the matching view;
     an unknown hash falls back to `goals`.

## Acceptance criteria

- `cd ralphman && node tests/run-all.js` passes with all test files green.
- Switching views updates `location.hash`, `body[data-active-view]`, and
  `aria-current` on exactly one nav button.
- Loading the page with `#chat` in the URL opens the chat view; an unknown
  hash opens the goals view.

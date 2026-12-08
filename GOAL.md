# Goal

Replace the `.hidden` CSS class convention with the native HTML `hidden`
attribute across the RalphMan frontend.

## Background (already investigated — do not re-investigate)

`ralphman/static/css/base.css` defines `.hidden { display: none; }` and
`ralphman/static/css/layout.css` defines `.view.hidden` and
`.panel.hidden`. JS toggles the class in:

- `ralphman/static/js/nav.js` (~line 18, view sections)
- `ralphman/static/js/goals.js` (~lines 67, 73, editor panel)
- `ralphman/static/js/runs.js` (~lines 71, 75, 110, 250, run/iteration detail)
- `ralphman/static/js/chat.js` (~lines 18–19, empty state vs thread)
- `ralphman/static/js/confirm.js` (~lines 23, 37, modal overlay)

`index.html` also ships `class="hidden"` on several elements. The native
`hidden` attribute is semantic, queryable via `[hidden]`, and understood by
screen readers; the class is only a styling convention.

## Required changes

1. **`ralphman/static/index.html`**
   - Replace `class="hidden"` with the `hidden` attribute on all elements
     that start hidden (view sections, editor panel, chat thread, run
     detail, iteration detail, confirm overlay).
2. **`ralphman/static/js/*.js`**
   - Replace every `classList.add/remove/toggle("hidden", ...)` with the
     native attribute: `el.hidden = true/false` or
     `el.toggleAttribute("hidden", force)`.
3. **`ralphman/static/css/base.css` and `ralphman/static/css/layout.css`**
   - Remove the `.hidden`, `.view.hidden` and `.panel.hidden` rules (the
     browser default for `[hidden]` is `display: none`). Check
     `components.css` for any other `.hidden` rules and remove them too.
4. **`ralphman/tests/*.js`**
   - Update the harness and per-module tests to assert on the `hidden`
     attribute instead of the class.

## Acceptance criteria

- `cd ralphman && node tests/run-all.js` passes with all test files green.
- `cd ralphman && python -m unittest discover -s tests -p "test_*.py"` passes.
- No JS file contains `classList` calls with `"hidden"`; no CSS file defines
  a `.hidden` rule; `index.html` contains no `class="hidden"`.

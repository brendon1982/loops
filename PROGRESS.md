# Progress

## Done

Replaced the `.hidden` CSS class convention with the native `hidden`
attribute across the RalphMan frontend.

- `static/index.html`: all `class="hidden"` occurrences replaced with the
  `hidden` attribute (view sections, chat thread, confirm overlay; editor
  panel and run detail were already migrated).
- `static/js/*.js`: already migrated in a previous iteration
  (`el.hidden = true/false`, `toggleAttribute("hidden", force)`); verified
  no `classList` calls with `"hidden"` remain.
- CSS: removed `.hidden` from `base.css`, `.view.hidden` and `.panel.hidden`
  from `layout.css`, and `.chat-empty.hidden` / `.chat-thread.hidden` /
  `.modal-overlay.hidden` (plus their explanatory comments) from
  `components.css`. Browser default for `[hidden]` is `display: none`.
- `tests/harness.js`: `hidden` is now a real attribute-backed property
  (getter/setter + `toggleAttribute("hidden", force)` support); the HTML
  parser sets `_hidden` for the bare `hidden` attribute.
- Tests: `hasClass("hidden")` assertions in nav/current-loop/goals tests
  switched to `.hidden`; the CSS regression test in `chat.test.js` now
  asserts no `.hidden` class rule exists in any stylesheet.

## Verification

- `node tests/run-all.js`: 9/9 test files passed.
- `python -m unittest discover -s tests -p "test_*.py"`: 106 tests OK.
- Greps confirm: no `classList` + `"hidden"` in JS, no `.hidden` rule in
  CSS, no `class="hidden"` in index.html.
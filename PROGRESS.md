# Progress — Goal MD-A (markdown.js render utility)

## Status: COMPLETE — full suite green

All deliverables done and verified:

- `ralphman/static/partials/foot.html` — vendor script tags
  (`js/vendor/marked.umd.js`, `js/vendor/purify.min.js`) with a vendoring
  comment (marked v18.4.1 MIT, DOMPurify 3.5.1 Apache-2.0/MPL-2.0), then
  `js/markdown.js`, before all module scripts.
- `ralphman/static/js/markdown.js` — `renderMarkdown(text)`: null-safe
  (`null`/`undefined` -> `""`), marked.parse -> DOMPurify.sanitize only,
  conservative marked options, plain-script style like format.js.
- `ralphman/tests/dom-shim.js` — shim window is now self-referential
  (`win.window = win`), which is what DOMPurify's factory needs to resolve
  its window in a vm context. With that, `DOMPurify.isSupported === true`
  and sanitize works against the shim (script stripped, onerror stripped,
  javascript: hrefs dropped).
- `ralphman/tests/load.js` — loads `vendor/marked.umd.js` and
  `vendor/purify.min.js` unmodified into a nested vm context whose global
  is the shim window, copies `marked`/`DOMPurify` into the main context,
  loads `markdown.js` with the client modules, and exports
  `renderMarkdown`, `marked`, `DOMPurify` via `__exports`.
- `ralphman/tests/markdown.test.js` — 13 tests: headings, bold/italic/
  inline code, fenced code, ul/ol, links render + `javascript:`
  neutralized, raw `<script>` and `<img onerror=...>` inert,
  null/undefined/empty -> "", realistic multi-paragraph end-to-end.
  Auto-registered in `run-all.js` (it globs `*.test.js`).

## Verification

- `node tests/run-all.js` -> 18/18 test files passed, RESULT: PASS.
- `python run_tests.py` -> RESULT: PASS (js: PASS).
- No vendor files edited; no view code changed (chat.js untouched).

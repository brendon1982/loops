# Goal MD-A: Markdown render utility (marked + DOMPurify) with tests

Build the shared Markdown rendering utility that later goals will wire
into the chat and other model-text surfaces. This goal delivers the
utility, its test-harness support, and its unit tests ONLY — no UI
wiring. Do not change how chat.js or any view renders messages.

## Background

- The project is dependency-free by convention, with one agreed
  exception: two vendored browser libraries now live in
  `ralphman/static/js/vendor/`:
  - `marked.umd.js` (UMD build; exposes global `marked`)
  - `purify.min.js` (DOMPurify UMD build; exposes global `DOMPurify`)
- These are loaded as plain `<script>` tags (see
  `ralphman/static/partials/foot.html`). There is no bundler, no npm,
  no ES modules anywhere. Match that style.
- Client JS modules are plain scripts that declare top-level functions;
  shared pure helpers live in `ralphman/static/js/format.js`.
- Tests run under Node via `ralphman/tests/load.js`, which loads the
  client modules into a `vm` context with a fake DOM
  (`ralphman/tests/harness.js`). The vendor scripts are NOT currently
  loaded there — that is part of this goal.

## What to build

1. **Vendor script tags in `foot.html`.** Add, before the existing
   module scripts:

   ```html
   <script src="js/vendor/marked.umd.js"></script>
   <script src="js/vendor/purify.min.js"></script>
   ```

   Add a short comment noting these are vendored third-party builds
   (pinned versions/date if discoverable from the file headers) and
   must not be edited.

2. **New module `ralphman/static/js/markdown.js`** with a single
   exported-style top-level function (plain script style, like
   `format.js`):

   ```js
   // renderMarkdown(text) — untrusted text in, sanitized HTML string out.
   // The ONLY sanctioned path from model/user text to innerHTML.
   function renderMarkdown(text) {
     // marked.parse first, DOMPurify.sanitize second, never the reverse.
     // Configure marked conservatively (e.g. no raw HTML passthrough if
     // the vendored build supports it) as defence in depth.
   }
   ```

   Requirements:
   - `renderMarkdown` must be null-safe (`null`/`undefined` -> `""`).
   - Output must be safe: `<script>`, event-handler attributes, and
     `javascript:` URLs must not survive (DOMPurify handles this; do
     not hand-roll sanitization).
   - Load `markdown.js` in `foot.html` after the vendor scripts and
     before its eventual consumers.

3. **Test harness support (`ralphman/tests/load.js`).** Load the two
   vendor scripts into the vm context before the client modules, and
   expose `renderMarkdown` (and, if convenient for tests, `marked` /
   `DOMPurify`) via `__exports`. The vendor UMD builds detect the
   absence of `module`/`exports` and attach to the context global —
   verify this works in the vm context; if the UMD wrapper misbehaves
   there, adapt (e.g. run the vendor file with a small shim that
   captures the global) rather than editing the vendor files.

4. **Unit tests — new `ralphman/tests/markdown.test.js`**, following
   the style of the existing `*.test.js` files and registered in
   `ralphman/tests/run-all.js`. Cover at least:
   - Headings, bold, italic, inline code, fenced code blocks.
   - Unordered and ordered lists.
   - Links render; `javascript:` URL links are neutralized.
   - Raw `<script>` and `<img onerror=...>` in the input do not
     produce live script/handlers in the output.
   - Null/undefined/empty input returns `""`.
   - A basic end-to-end: a realistic multi-paragraph model message
     renders to expected HTML structure.

5. **Full suite green.** `python run_tests.py` (or the project's
   standard test entry point) must pass, including the new tests and
   all existing ones.

## Constraints

- Do NOT modify `ralphman/static/js/vendor/*` — they are vendored
  builds; treat them as read-only.
- Do NOT wire `renderMarkdown` into chat.js or any view in this goal.
  A later goal (MD-B) does the UI wiring.
- Do not add npm/package.json or any build step.
- Keep the utility pure: no DOM access, no state, no globals beyond
  the function declaration itself (same contract as `format.js`).

## Definition of done

- `foot.html` loads the vendor scripts and `markdown.js` in the right
  order, with the vendoring comment.
- `renderMarkdown` exists in `markdown.js`, is null-safe, and is the
  single parse-then-sanitize path.
- `load.js` loads the vendor scripts into the vm context and exports
  `renderMarkdown`; `markdown.test.js` covers the cases above and is
  registered in `run-all.js`.
- The full test suite passes.
- No view code changed; no vendor files edited.

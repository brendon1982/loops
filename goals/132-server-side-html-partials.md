# Goal

Split `ralphman/static/index.html` into server-side partials that are
spliced together by `server.py` when serving the page, so the HTML can grow
without any single file becoming hard for agents to read. The served
document must remain one complete HTML page — no client-side fetching or
DOM injection.

## Background (already investigated — do not re-investigate)

- `ralphman/static/index.html` is currently 226 lines: `<head>`, header,
  side nav, six `<section class="view">` blocks (goals, chat, feeder,
  current-loop, settings, logs), the confirm modal, and the script tags.
- `ralphman/server.py` serves it in `_serve_static` (~line 707), reached via
  the routing at ~line 703: `path == "/" or path == "/index.html"` calls
  `_serve_static("index.html", "text/html; charset=utf-8")`. It reads the
  file, sends `Content-Type`, `Content-Length` and `Cache-Control: no-cache`
  headers, and writes the bytes.
- `ralphman/tests/test_server.py` contains the existing server tests.
- The JS modules (`main.js` and friends) wire everything by element ID; the
  DOM structure and all IDs must not change.

## Required changes

1. **`ralphman/static/partials/` (new directory)**
   - Split the page body into partial files, one per view plus shared
     chrome, e.g.:
     - `partials/head.html` — everything inside `<head>` (meta, title, CSS
       links) plus the opening `<body>` and `<header>`.
     - `partials/nav.html` — the `<nav class="side-nav">` block.
     - `partials/view-goals.html`, `partials/view-chat.html`,
       `partials/view-feeder.html`, `partials/view-current-loop.html`,
       `partials/view-settings.html`, `partials/view-logs.html` — one
       `<section class="view">` each.
     - `partials/modal.html` — the `#confirm-overlay` block.
     - `partials/foot.html` — the `<script>` tags and closing tags.
   - Each partial is a plain HTML fragment (or, for head/foot, the
     surrounding tags) with a leading comment naming it.
2. **`ralphman/static/index.html`**
   - Convert it into a template with placeholder markers, one per partial,
     e.g. `<!-- partial: nav.html -->`. Keep the file itself small and
     readable as the page skeleton.
3. **`ralphman/server.py`**
   - Add a small render function (e.g. `_render_index()`) that reads
     `index.html`, replaces each `<!-- partial: NAME -->` marker with the
     contents of `static/partials/NAME`, and returns the assembled bytes.
     - Resolve partial names against `STATIC_DIR/partials/` only; reject
       names containing `..` or `/` (same safety posture as the existing
       path check in `_serve_static`).
     - Fail loudly (500) if a marker references a missing partial.
   - Route `/` and `/index.html` through the render function instead of
     `_serve_static("index.html", ...)`, keeping the same headers
     (`text/html; charset=utf-8`, `Content-Length` of the assembled body,
     `Cache-Control: no-cache`).
   - Ensure a direct request for `/index.html` still returns the assembled
     page, not the raw template with markers.
4. **`ralphman/tests/test_server.py`**
   - Add tests: `GET /` returns a page containing the assembled sections
     (e.g. `id="goal-list"`, `id="chat-thread"`, `id="confirm-overlay"`)
     and no `<!-- partial:` markers; a marker referencing a missing
     partial yields a 500; path traversal in a marker name is rejected.

## Acceptance criteria

- `cd ralphman && python -m unittest discover -s tests -p "test_*.py"` passes.
- `cd ralphman && node tests/run-all.js` passes (JS tests load the DOM; if
  the harness reads `index.html` directly, update `ralphman/tests/load.js`
  to use the assembled page or the partials — the DOM the tests see must be
  equivalent).
- `GET /` and `GET /index.html` return the fully assembled page with no
  `<!-- partial:` markers in the response body.
- All existing element IDs and the DOM structure are unchanged; the UI
  behaves identically in a browser.
- No new view requires editing more than one partial file plus the
  skeleton.

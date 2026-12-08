# Progress

## Status: COMPLETE — all tests pass

## What was fixed this iteration

1. **Test bug (4 failures):** `IndexRenderTest` and the two HTTP 500 tests
   called `_render_index()` / `urlopen` *inside* the `with open(...)` block
   that wrote the modified template, so the write was not yet flushed and the
   server read the original file. Moved the assertion calls outside the
   `with` block in `tests/test_server.py`.
2. **Assembled page must start with `<!DOCTYPE html>`:** removed the leading
   explanatory comment from `static/index.html` (the skeleton now starts
   directly with `<!-- partial: head.html -->`) and moved the naming comment
   in `partials/head.html` to *after* the doctype line.

## Verification

- `cd ralphman && python -m unittest discover -s tests -p "test_*.py"` —
  113 tests, OK.
- `cd ralphman && node tests/run-all.js` — 9/9 test files passed.
- HTTP tests confirm `GET /` and `GET /index.html` return the assembled page
  with correct headers and no `<!-- partial:` markers; missing/traversal
  partial markers yield 500.

## Final state

- `static/partials/` holds 10 partials (head, nav, 6 views, modal, foot).
- `static/index.html` is a small skeleton of `<!-- partial: NAME -->` markers.
- `server.py` `_render_index()` assembles the page, rejects `..`/`/`/`\` in
  partial names, raises on missing partials (500 via the route).
- DOM structure and element IDs unchanged; JS tests load the assembled DOM.
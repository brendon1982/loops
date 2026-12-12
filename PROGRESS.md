# Progress — Goal 57: content-visibility: auto on chat messages

## Done
- Added `content-visibility: auto; contain-intrinsic-size: auto 200px;` to
  the `.chat-message` rule in `ralphman/static/css/chat.css` (purely
  additive; existing declarations untouched).
- Applied the same two declarations to `.event-list li` in
  `ralphman/static/css/runs.css` — the runs/logs view has an analogous
  per-item class, and nothing measures event items programmatically
  (no scrollHeight/offsetHeight/getBoundingClientRect reads in runs.js;
  the only scroll measurements are in dom.js against the chat scroll
  container, which is untouched).
- Did NOT touch `.chat-messages` (scroll container) or inner bubbles.
- Full test suite green: 134 python modules / 1729 tests, 18 JS files,
  0 failures.

## Notes
- Browser is not available in this environment, so the manual scroll /
  stick-to-bottom / expansion-restore checks could not be performed
  here. The change is CSS-only and additive; `content-visibility: auto`
  keeps elements in the DOM and in the scroll area, and the `auto`
  keyword in `contain-intrinsic-size` preserves size caching so
  scrollbars stay stable. Stick-to-bottom logic in dom.js reads
  scrollHeight/scrollTop of the container, which remains accurate
  because rendered sizes are remembered.
- Chosen value: `auto 200px` (the goal's starting estimate); no manual
  testing indicated a need to adjust.

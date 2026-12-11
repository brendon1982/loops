# Goal H6: innerHTML sweep — replace remaining innerHTML writes with dom.js helpers

Follow-up to the helper-adoption series (H1–H5), from a fresh audit of
`ralphman/static/js/` (2026-12-07). H1 already converted the
`innerHTML = ""` container wipes to `clear()`; this goal covers the
remaining `innerHTML` writes found outside helper functions.

## Audit results

Current `innerHTML` usages in `ralphman/static/js/` (no
`insertAdjacentHTML`/`outerHTML` anywhere):

1. **Container wipes (`innerHTML = ""`)** — should already be `clear()`
   after H1; verify none remain:
   - `board-goal-dialog.js` `renderFilteredEvents` (~L104) and the
     reset path (~L544-545: `goalEvents`, `goalHistory`);
   - `board-pipeline.js` `renderFeaturePipeline` (~L184);
   - `chat.js` reset path (~L433) and `renderMessages` (~L712);
   - `runs.js` `renderEvents` (~L446).
   If H1 has landed, these are done — skip. If any remain, convert to
   `clear(container)` per H1's behaviour note.

2. **Static template assignments in custom-element constructors** —
   the two remaining non-helper writes:
   - `confirm.js` (~L91): `ConfirmDialogElement` constructor sets
     `root.innerHTML = CONFIRM_DIALOG_TEMPLATE` on its shadow root;
   - `tool-bubble.js` (~L80): `ToolBubbleElement` constructor sets
     `root.innerHTML = TOOL_BUBBLE_TEMPLATE` on its shadow root.
   Both are static, trusted markup (no interpolation of user data), so
   this is a consistency goal, not a security fix. Options, in
   preference order:
   a. Leave as-is and document why (shadow-root template seeding is a
      common, safe idiom) — acceptable outcome;
   b. Convert to a shared `setTemplate(shadowRoot, template)` helper in
      `dom.js` if the team wants zero `innerHTML` in view code.

## What to build

1. Verify item 1: grep for `innerHTML` in `ralphman/static/js/`; any
   `= ""` wipe still present converts to `clear()`.
2. Decide item 2 (document the decision in the goal's completion
   notes): keep the two constructor template assignments with a
   comment, or add `setTemplate` to dom.js and adopt it in both
   constructors.
3. Tests: if `setTemplate` is added, cover it in `dom.test.js`
   (template lands in the shadow root, previous content replaced).
   Full suite must pass (`python run_tests.py`).

## Constraints

- No behaviour changes; the rendered DOM must be identical.
- Do not touch the H1–H5 sites beyond verifying item 1.
- The relay loop may be editing these files concurrently — re-read
  each file immediately before editing and re-run the grep first.

## Definition of done

- No `innerHTML` writes remain in `ralphman/static/js/` outside
  `dom.js` (or the two constructor sites are explicitly kept with a
  justifying comment); the suite is green.

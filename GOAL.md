# Goal 73: Extract generic DOM helpers into dom.js

Depends on goal 72 (format.js exists; `truncate`/`formatDate` have
moved out of board-helpers.js).

## Context

`ralphman/static/js/dom.js` is the tiny DOM helper layer (h,
renderList, clear, byId). The board refactor audit found several
generic DOM patterns that live in view modules but belong in dom.js,
plus duplicated implementations in chat.js and feeder.js.

## What to build

1. **`setMessage(node, text, severity)`** — generic, node-taking
   version of the board-helpers.js `setMessage` (~line 29): set
   textContent, remove "error"/"warning" classes, add the severity
   class when it is "error" or "warning". Adopt:
   - `board-helpers.js`: keep a thin board wrapper that resolves
     `#board-message` via byId() and delegates (board.js and the
     dialog modules call `setMessage(text, severity)` unchanged);
   - `chat.js` (~line 566): delete the private copy, call the
     generic one with `el.chatMessage`;
   - `goals.js` (~line 113) and `settings.js` (~line 100): delete
     the boolean-`isError` copies, call the generic one with
     `isError ? "error" : undefined`.

2. **`isAtBottom(node)` / `scrollBottom(node)`** — move from
   `board-helpers.js` (~lines 38/42) to dom.js, keeping the 40px
   threshold. Adopt:
   - `chat.js` (~lines 552/558): delete the private `isAtBottom` /
     `scrollToBottom` copies (same 40px BOTTOM_THRESHOLD), call the
     generic ones with `el.chatMessages`;
   - `feeder.js` (~lines 71–74): replace the inline
     scrollHeight/scrollTop/clientHeight math in `appendLog` with
     `isAtBottom(node)` / `scrollBottom(node)`.

3. **`textNode(className, text)`** — move from `board-helpers.js`
   (~line 189) to dom.js unchanged (it is generic: a `<pre>` with
   class + textContent). All existing callers keep working via the
   shared global scope.

4. **`renderEmpty(container, className, text)`** — new: `clear()`
   the container then append `textNode(className, text)`. Adopt at
   the nine empty-placeholder sites across the board files (search
   for `board-history-empty` and the "No tags."/"No goals yet."
   placeholders in board-goal-dialog.js, board-feature-dialog.js,
   board-pipeline.js). In `board-pipeline.js`'s `appendPipelineEvent`
   (~line 353), centralize the "drop the placeholder when real
   events land" hack so the placeholder class/name is defined in one
   place.

5. **`makeToggle(trigger, body, opts)`** — new: the hidden-toggle +
   `aria-expanded` sync pattern, with an optional `onExpand`
   callback. Adopt:
   - `board-pipeline.js` `buildPipelineRun` (~line 244) and
     `buildPipelineStep` (~line 267) — the step's toggle passes an
     `onExpand` that lazily loads the transcript;
   - `board-helpers.js` `buildCollapsible` (~line 244) — its expand
     function also mutates the seq Set; keep that in the callback.

6. **`setHidden(node, bool)`** — thin wrapper over
   `toggleAttribute("hidden", ...)`. Opportunistic adoption in the
   board files only where it clearly reads better; do not churn
   every call site.

## Constraints

- dom.js stays dependency-free (no imports, no references to board
  or chat state).
- Behaviour must be identical at every adopted call site (same
  classes, same aria attributes, same scroll semantics).
- Update `tests/load.js` and the foot partial only if a new file is
  added (dom.js is already loaded first).
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- dom.js exports setMessage/isAtBottom/scrollBottom/textNode/
  renderEmpty/makeToggle/setHidden; chat.js, feeder.js, goals.js,
  settings.js and the board files each contain exactly one
  implementation of these patterns; dom.test.js covers the new
  helpers and the full suite is green.
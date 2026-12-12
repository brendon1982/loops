# Goal 58: Lazy detail hydration for `<tool-bubble>`

Tool-call and tool-result bubbles are the highest-quantity elements in
a chat. Today `<tool-bubble>` (ralphman/static/js/tool-bubble.js)
writes the full payload into a shadow-DOM `<pre>` at construction
time, even though collapsed bubbles never show it. For large payloads
(big `read_file` results, long command output) this retains the entire
text in the DOM for the life of the view and pays serialization cost
for every message on every render.

This goal makes detail population lazy: the payload string is held on
the element as a JS property and written into the `<pre>` only on the
first expansion. Subsequent toggles are free.

## Current behavior (read this first)

- `tool-bubble.js`: the `detail` setter does
  `this._detail.textContent = String(value)` immediately; the
  `expanded` setter only flips `_detail.hidden`. The `detail` getter
  reads `this._detail.textContent`.
- Consumers (both must be updated or verified compatible):
  - `ralphman/static/js/chat-messages.js` — `buildCollapsibleBubble`
    sets `bubble.summary` then `bubble.detail`, then may set
    `bubble.expanded = true` to restore expansion state from
    `state.expandedSeqs`.
  - `ralphman/static/js/runs.js` (~line 298) — same pattern for the
    logs view; it listens for `toggle` to mirror chrome onto the list
    item.
- The `toggle` CustomEvent contract (bubbles: true, fires on every
  expansion change including programmatic) must not change.

## Design

1. **Store, don't write.** The `detail` setter stores the string on
   the element (e.g. `this._detailText = String(value ?? "")`) and
   leaves the `<pre>` empty. The `<pre>` starts empty in both states.
2. **Hydrate on first expand.** In the `expanded` setter, when
   expanding and `_detailText` is set but the `<pre>` has not been
   hydrated yet, write the text into the `<pre>` first, then unhide.
   Collapsing again does not clear the `<pre>` (re-expand stays free).
3. **Getter contract.** The `detail` getter must keep returning the
   payload string whether or not hydration has happened: return
   `this._detailText` (the stored string) rather than reading
   `_detail.textContent`. This keeps the public property contract
   identical for both consumers.
4. **Setting detail while expanded.** If `detail` is assigned after
   the element is already expanded and hydrated, update the `<pre>`
   too (or re-hydrate), so the visible content never goes stale.
   Current call sites always set detail before expanded, but the
   component should not silently break the invariant.
5. **Summary is unchanged** — it is one short line and must stay
   eagerly populated (it is the collapsed-state content).

## Optional companion optimization (chat view only)

`toolResultSummary` in `ralphman/static/js/chat-helpers.js` does
`content.split("\n")` on every tool result. Replace with a
single-`indexOf("\n")` scan (first line + line count via a counting
loop or `match` only when needed) so the full split is avoided. Keep
the output string byte-identical for all inputs, including empty
content and single-line content. This is optional but cheap; if it
proves fiddly, drop it and note why.

## Tests

There is no JS test harness in this repo (tests/ is Python-only).
Verify by:

1. Manual: open a chat with tool calls and tool results. Confirm
   collapsed bubbles show the one-line summary; expanding shows the
   full payload; collapsing and re-expanding is instant.
2. Manual: expansion-state restore — expand a bubble, reopen the chat
   (full re-render path), confirm it comes back expanded with content.
3. Manual: the runs/logs view (`view-logs`) behaves identically —
   expand/collapse, chrome mirroring (▸/▾ glyph, collapsed class).
4. Manual: a large tool result (e.g. a long command output) renders
   collapsed without lag on chat open.
5. Run the full Python test suite (`run_tests.py`) before completing;
   it must stay green (no Python changes expected, but the suite is
   the regression gate).

## Constraints

- The `toggle` event contract and the `summary`/`detail`/`expanded`
  property names must not change.
- Both consumers (chat-messages.js, runs.js) must be verified against
  the new behavior; update them only if the contract change requires
  it (the getter change in step 3 should make both work unchanged).
- No new dependencies; no new files; no allowlist changes.
- Commit only when verified; concise commit message.

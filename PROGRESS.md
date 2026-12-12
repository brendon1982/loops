# Progress — Goal 58: Lazy detail hydration for `<tool-bubble>`

## Status: COMPLETE — all verification green

## Done

1. **`ralphman/static/js/tool-bubble.js` — lazy hydration implemented:**
   - `detail` setter stores the string on `this._detailText` and leaves
     the `<pre>` empty; `_hydrated` flag tracks whether the `<pre>` holds
     the current text.
   - `expanded` setter hydrates on first expand (writes `_detailText` into
     the `<pre>`, then unhides); collapsing does not clear the `<pre>`.
   - `detail` getter returns `this._detailText` (public contract unchanged).
   - Setting `detail` while collapsed marks `_hydrated = false` so the next
     expansion re-hydrates; setting `detail` while expanded updates the
     `<pre>` immediately.
   - `toggle` event contract and property names unchanged.
2. **`ralphman/static/js/chat-helpers.js` — `toolResultSummary` optimized:**
   replaced `split("\n")` with one `indexOf` scan + charCode line count.
   Verified byte-identical output vs the old implementation on 14 cases.
3. **Consumers verified compatible:** chat-messages.js and runs.js both set
   `summary` then `detail` then optionally `expanded = true` — no changes
   needed to either.
4. **`ralphman/tests/runs.test.js` fixed:** the "shows assistant tool call
   details" test asserted on `events[0].detail`, but `events[0]` is the
   wrapper `<li>` (runs.js `buildCollapsible` wraps the `<tool-bubble>` in
   an `li` with head chrome), which has no `detail` property — hence the
   "Cannot read properties of undefined" failure. Fixed by locating the
   bubble via `events[0].find((c) => c.tagName === "TOOL-BUBBLE")` (same
   pattern chat.test.js uses) and asserting on `bubble.detail` /
   `bubble.fullText`.
5. **Final verification:**
   - `node ralphman/tests/runs.test.js` — 31 passed, 0 failed.
   - Full `python run_tests.py` — VERDICT: PASS; python 1729 tests green,
     js 18 files 0 failed.
   - Scratch files `verify_tmp.js` / `dbg_tmp.js` deleted.

Committed as "Goal 58: lazy detail hydration for tool bubbles".

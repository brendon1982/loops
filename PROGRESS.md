# Progress — Goal 67: Lazy windowed rendering for the chat thread

## This iteration (ninth pass) — COMPLETE: all tests green

- **Fixed failure 2** ("a prepended tool bubble restores its expansion
  state"): the test fixture's parity was inverted — `i % 2 === 1` made
  ODD seqs user messages, so seq 1 (the first prepended div) was a user
  message with no TOOL-BUBBLE child, and `first.find(...)` returned null
  (the failing `expect(bubble).toBeTruthy()`). Flipped the parity to
  `i % 2 === 0` so odd seqs are tool results; this also makes seq 51
  (the in-window bubble after the reconnect refetch) a tool result as
  the test's comments assume. Removed the TEMP DEBUG block.
- **Verification**: `node tests/chat.test.js` = 93 passed, 0 failed;
  `node tests/run-all.js` = 18/18 files passed; `python run_tests.py`
  = VERDICT PASS (python 1829 tests, js 18 files, 0 failures).
- No TEMP DEBUG / DBG remnants remain in tests or static/js.
- Committed with a message noting the rAF-scroll-handler-vs-sentinel
  choice.

## This iteration (eighth pass) — failure 1 fixed; failure 2 still open

- **Fixed failure 1** ("a live message while scrolled up appends without
  yanking the view"): the test set `area._childHeight = 60` AFTER the
  render, but the fake DOM only grows `scrollHeight` at append time, so
  scrollHeight stayed 0 and the stick-to-bottom logic misfired. Fix:
  the test now sets `area.scrollHeight = 100 * 60` explicitly after the
  `_childHeight`/`clientHeight` assignments (with an explanatory
  comment). TEMP DEBUG block removed from that test.
- **Result**: `node tests/chat.test.js` = **92 passed, 1 failed** (was
  91/2). The only remaining failure is failure 2.
- **Failure 2 diagnosis (in progress)**: "a prepended tool bubble
  restores its expansion state" fails with `expected value to be truthy,
  got null`. A TEMP DEBUG print was added right after `bubble.click()`
  (chat.test.js ~line 2552) to dump `expandedSeqs`, `bubble.expanded`,
  and the bubble's listener keys — but the debug line never appeared in
  the output, which means the failure happens BEFORE the debug print:
  the failing assertion is one of the earlier ones in the test
  (`expect(bubble).toBeTruthy()` at the `first.find(...)` lookup, or
  `expect(bubble.expanded).toBeFalsy()`, or the `expect(messageDivs())
  .toHaveLength(150)` / `renderedFrom` checks). Most likely
  `first.find((c) => c.tagName === "TOOL-BUBBLE")` returns null — i.e.
  the prepended chunk's tool bubble is not found in `messageDivs()[0]`
  (note: `find` on a FakeElement searches descendants, but the
  `children` HTMLCollection proxy has no `find` — the test calls
  `.find` on the DIV wrapper, which is a FakeElement, so that should
  work; verify whether the wrapper is actually the upgraded/swapped
  node or whether the fragment-insert path leaves the bubble nested
  differently). Next iteration: move the TEMP DEBUG print to the TOP of
  the test body (before the first assertion) and print
  `messageDivs().length`, `messageDivs()[0].tagName`,
  `messageDivs()[0].children.map(c => c.tagName)`, and
  `chat.state.renderedFrom` to see exactly which assertion fails and
  what the prepended DOM looks like.

## Done this iteration

- **New module `ralphman/static/js/chat-window.js`** — `createChatWindowModule(deps)`
  with `CHAT_WINDOW_SIZE = 100` and `CHAT_PREPEND_MARGIN_PX = 600`.
  Trigger choice: **rAF-throttled scroll handler** (not IntersectionObserver
  sentinel) — the fake DOM has no IntersectionObserver and a scroll handler
  keeps the prepend logic testable. Exposes `attach`/`detach`/`prependChunk`/
  `maybePrepend`. Prepend: slice previous chunk from `state.allMessages`,
  capture `prevHeight`/`prevTop`, build nodes via `buildMessageNode` into a
  DocumentFragment, insert before the first child, restore
  `scrollTop = scrollHeight - prevHeight + prevTop`, update
  `state.renderedFrom`; detaches the listener when `renderedFrom` hits 0.
- **`chat-messages.js`** — extracted `buildMessageNode(message)` from
  `appendMessage` (append path unchanged, stick-to-bottom untouched);
  `renderMessages` now retains `state.allMessages`, renders only the last
  100 messages, sets `state.renderedFrom`, pins to bottom, and re-arms the
  window module's scroll listener. Returns `buildMessageNode` too.
- **`chat.js`** — added `state.allMessages`/`state.renderedFrom`; constructs
  the window module (wired to the messages module's builder); resets both
  fields + `windowModule.detach()` in `syncPanels()` and in `open()`.
- **Load order** — `chat-window.js` added before `chat-messages.js` in
  `static/partials/foot.html` and `tests/load.js`; `createChatWindowModule`
  exported in load.js `__exports`.
- **Test harness** — `harness.js`: added `FakeElement.removeEventListener`,
  `doc.createDocumentFragment`, and fragment-aware `insertBefore` (moves
  children in order). `load.js`: added `requestAnimationFrame` (setTimeout
  stand-in) to the vm context.
- **Tests** — 8 new tests in `chat.test.js` covering: windowed initial
  render (100 of 250, pinned bottom), prepend on scroll-up with delta
  restore, repeated scroll-ups until exhausted + listener detach, no
  prepend beyond the 600px margin, live append while scrolled up, reconnect
  refetch resetting the window, chat switch mid-scroll-up leaving no stale
  chunks, and expansion-state restore for prepended tool bubbles.
  Fixed one test-helper bug: `flush()` is setImmediate-based and does not
  let the rAF (setTimeout) stand-in fire — the scroll helper now awaits a
  real `setTimeout(0)` tick.

## Verification so far

- Full JS suite (`node tests/run-all.js`): 18/18 files passed BEFORE the new
  tests were added.
- `node tests/chat.test.js` after adding tests: 87 passed, 6 failed — all 6
  failures were the flush-vs-rAF timing issue; the helper fix was applied
  but **the suite has NOT been re-run since the fix**.

## This iteration (second pass)

- Re-ran `node tests/chat.test.js`: 90 passed, 3 failed (down from 6).
- **Fixed harness bug**: `FakeElement.removeChild` now shrinks `scrollHeight`
  by `_childHeight` (mirror of append/insert). Without it, `clear()` in
  `renderMessages` left stale scrollHeight, breaking the delta-restore math
  in the prepend tests.
- **Fixed real bug in `appendMessage`** (chat-messages.js): live appends now
  `state.allMessages.push(message)` — previously the retained transcript
  never grew on live messages, so the prepend path would slice stale data.
- **Fixed real bug in `renderMessages`**: `state.allMessages =
  messages.slice()` — the reconnect refetch reuses the open() fetch's cached
  record; pushing live messages onto the caller's array corrupted it
  (observed: allMessages grew to 350 with duplicated seqs 1..2).
- After both fixes: 88 passed, 5 failed. The 5 failures are all in the
  windowing tests and share one root cause: **`state.allMessages` ends up
  with duplicated messages** (e.g. 250 expected, 350 got; prepend slices
  the wrong chunk; live-append test sees a doubled transcript). The
  duplication happens somewhere in the open() path — `open()` resets
  `allMessages = []` then `renderMessages` slices the fetched array, so the
  duplication must come from the fetch/api layer or the fixture being
  fetched twice and both renders landing. NOT yet diagnosed.

## This iteration (third pass)

- Re-ran `node tests/chat.test.js`: still 88 passed, 5 failed (same 5
  windowing tests; no regression).
- **Diagnosis progress (code review, no fix yet)**: traced the open path
  end-to-end — `open()` → `loadGuarded(api.getChat)` → `renderMessages`
  (slices into `state.allMessages`, resets seqTracker) → `syncPanels()`
  (only resets when `state.selected` is falsy — it is set, so no reset)
  → `renderList()`. `api.getChat` has no caching; `installFetch` returns
  the route body object by reference (no merge); `chatsFixture()` returns
  fresh copies. Nothing in the traced path can produce 350 messages from
  a 250-message fixture, and the standalone dbg4 script (same flow) shows
  the correct 100/150. Conclusion: the duplication is **test-environment
  dependent** — most likely state leaking between tests (e.g. a prior
  test's stream stub emitting into the next test's handlers, or the
  shared custom-element registry / vm context carrying over), NOT a bug
  in the production code paths reviewed.
- Verified `isAtBottom`/`scrollBottom` (dom.js) and `clear()` semantics
  are consistent with the prepend delta math; no issue found there.

## This iteration (fourth pass)

- Re-ran `node tests/chat.test.js`: still 88 passed, 5 failed (same 5
  windowing tests; no regression).
- **Code review of the full open path, no fix yet**: traced
  `open()` → `loadGuarded` → `renderMessages` (clear + seqTracker.reset
  + `allMessages = messages.slice()` + windowed append loop +
  scrollBottom + windowModule.attach) → `syncPanels` (early-returns when
  `state.selected` is set) → `renderList`. Verified: `api.request` has no
  caching; `installFetch` returns the route body by reference but
  `bigChatFixture(250)` builds a fresh array per test; `chatsFixture()`
  returns fresh copies; `clear()`/`removeChild` shrink scrollHeight
  symmetrically; the `children` HTMLCollection proxy is live over
  `_children`; `createDocumentFragment` + fragment-aware `insertBefore`
  move children in order; `upgradeWith` swaps node identity in place
  (parent `_children` index updated) and skips re-upgrade when the node
  is already an instance of the registered class; `isAtBottom`/`scrollBottom`
  math is consistent with the prepend delta restore; `wireStream`
  subscribes once per `chat` instance and each test builds a fresh
  `streamStub`, so no cross-test handler leak is visible in the stub.
- Conclusion so far: nothing in the traced production paths can turn a
  250-message fixture into 350 retained messages. The duplication is
  still test-environment dependent (state leaking between tests, or a
  pending timer/rAF from a prior test firing into the next test's DOM —
  the vm context shares the process-global timer queue and `scrollArea`
  uses real `setTimeout(0)`).

## This iteration (fifth pass)

- Re-ran `node tests/chat.test.js`: still 88 passed, 5 failed (same 5
  windowing tests; no regression).
- **Completed the full code review** — every module in the open path was
  read end-to-end this pass (chat.js, chat-messages.js, chat-window.js,
  chat-stream.js, chat-helpers.js, dom.js, api.js, format.js,
  tool-bubble.js, markdown.js, and the harness: FakeElement
  append/insert/remove/upgradeWith, makeHTMLCollection, fragments,
  sharedCustomElements, installFetch, loadGuarded, createSeqTracker,
  the runner and flush()). No production-code path can turn a 250-message
  fixture into 350 retained messages: `renderMessages` slices the fetched
  array, `appendMessage` pushes only past-dedupe messages, `open()` resets
  `allMessages` before rendering, `syncPanels` early-returns when a chat is
  selected, and the fetch mock returns the route body by reference with no
  caching. The duplication is confirmed test-environment dependent.
- **New lead from the review**: the vm context's `requestAnimationFrame`
  is `(fn) => setTimeout(fn, 0)` — a REAL process-global timer. A scroll
  event fired in one test (or a pending rAF from a prior test) can fire
  into a LATER test's DOM: `maybePrepend` reads whatever `state`/`el`
  the stale closure holds, and `prependChunk` inserts nodes into whatever
  container that closure references. This is the most plausible mechanism
  for both the 350-message duplication (a stale prepend slicing a prior
  test's `allMessages` into the current state) and the other 4 failures.
  Note the window module's `scrollPending` throttle and its `attach()`
  idempotency are per-module-instance, so a stale instance's listener
  survives on the OLD element only — but the rAF callback itself is not
  scoped to any element and runs `maybePrepend()` unconditionally.

## This iteration (sixth pass) — ROOT CAUSE FOUND

- Added temporary debug output to the first windowing test and re-ran
  `node tests/chat.test.js` (still 88 passed, 5 failed). The debug print
  shows, right after `flush()`:
  - `allMessages` = 350, `renderedFrom` = 150, DOM divs = 100 (correct),
    first seq = 1, last seq = 250, and **exactly 100 duplicated seqs:
    151..250** (the window chunk appears twice).
  - `fetchMock.calls` = only `GET /api/chats` + `GET /api/chats/c1` —
    the fixture was fetched exactly once. NOT a test-environment leak;
    the rAF/stale-timer hypothesis is dead.
- **Root cause (production bug in `renderMessages`, chat-messages.js)**:
  it sets `state.allMessages = messages.slice()` (250) and THEN renders
  the window by calling `appendMessage(messages[i])` for i=150..249.
  `appendMessage` pushes every past-dedupe message onto
  `state.allMessages` — and `seqTracker.reset()` was just called, so all
  100 window messages pass dedupe and get pushed a SECOND time.
  250 + 100 = 350 with seqs 151..250 duplicated. Matches the debug
  output exactly. This also explains the other 4 failures (prepend
  slices the wrong chunk from the duplicated array; live-append and
  chat-switch counts are off).
- **Second bug found by code review while diagnosing** (chat-window.js
  `prependChunk`): it inserts the chunk before `container.children[1]`
  with a comment about "the first child after the sentinel" — but the
  chosen trigger is a scroll handler with NO sentinel element, so
  `children[1]` skips the first rendered message and the chunk lands in
  the wrong place (explains "expected usermessage 151 to contain
  message 51"). Must be `container.children[0] || null`.
- The temporary debug block is still in chat.test.js (first windowing
  test) — remove it when fixing.

## This iteration (seventh pass) — both production bugs fixed; 2 test failures left

- **Fixed `renderMessages` (chat-messages.js)**: the window is now rendered
  directly (`buildMessageNode` + append, recording each seq via
  `state.seqTracker.shouldProcess`) instead of via `appendMessage`, so the
  retained transcript is no longer double-pushed. The 350-message
  duplication is gone.
- **Fixed `prependChunk` (chat-window.js)**: inserts before
  `container.children[0] || null` (no sentinel with the scroll-handler
  trigger); stale comment updated.
- **Removed the temporary DBG block** from the first windowing test.
- **Fixed harness fragment bug (tests/harness.js)**: `insertBefore` compared
  `child.tagName === "#FRAGMENT"` but the constructor uppercases tags, so
  the fragment branch never ran — fragments were inserted as single
  children (101 divs instead of 200). Now compares `"#fragment"` and moves
  each child individually at the reference index (in order, with
  scrollHeight growth and upgrade-on-insert per child).
- **Test fixes in chat.test.js**: restored the `area` declaration in the
  first windowing test (removed accidentally with the DBG block); added
  explicit `dom.customElements.upgrade(...)` calls in the tool-bubble
  prepend test (the fake DOM does not upgrade on fragment insert).
- Current state: `node tests/chat.test.js` = **91 passed, 2 failed**.

## Remaining failures (diagnosed, not yet fixed)

1. **"a live message while scrolled up appends without yanking the view"**
   — `expected 60 to be 300`. TEMP DEBUG in the test shows after the live
   append: `scrollTop: 60, scrollHeight: 60, renderedFrom: 150, divs: 101`.
   **scrollHeight is 60, not 6000** — the container's scrollHeight was
   reset somewhere between render and the append. Hypothesis: the
   `area._childHeight = 60` / `clientHeight = 100` assignments happen
   AFTER `flush()`, but something (a `clear()` from a re-render, or the
   scroll event's rAF firing late) wiped scrollHeight; OR the debug shows
   scrollHeight 60 because `clear()` ran with `_childHeight` still 0 and
   then... — actually most likely: the scroll event from a PREVIOUS test's
   `scrollArea` is irrelevant (fresh DOM per test); instead check whether
   `renderMessages`' `scrollBottom` + the test's late `_childHeight = 60`
   assignment leave scrollHeight at 0 (children were appended while
   `_childHeight` was 0, so scrollHeight stayed 0; setting `_childHeight`
   afterwards does NOT retroactively grow it). Then `scrollTop = 300`
   sticks, but the live append's `isAtBottom` sees `0 - 300 - 100 <= 40`
   → TRUE → stick fires → `scrollBottom` sets scrollTop = scrollHeight(60
   after append) = 60. **Fix: in this test (and any test that sets
   `_childHeight` after render), recompute scrollHeight manually after
   setting `_childHeight`, e.g. `area.scrollHeight = 100 * 60` — or set
   `_childHeight` before the render. Check the other passing tests: they
   set scrollTop small (100/2000) so the wrong isAtBottom verdict did not
   change their outcome.**
2. **"a prepended tool bubble restores its expansion state"** —
   `expected value to be truthy, got null`. The failing assertion is
   `expect(chat.state.expandedSeqs.has(51)).toBeTruthy()` (or the
   `has(1)` one — verify which line). Likely the same late-`_childHeight`
   issue is NOT involved; instead check whether `bubble.click()` on the
   manually-upgraded bubble dispatches "toggle" and whether the listener
   was attached (the listener is attached in `buildCollapsibleBubble` at
   build time — should be fine). Add a TEMP DEBUG print of
   `chat.state.expandedSeqs` after each click to see which seq is missing.

## Next step

1. ~~Fix failure 1~~ DONE (eighth pass): the live-append test now sets
   `area.scrollHeight = 100 * 60` after the `_childHeight` assignment;
   TEMP DEBUG removed; suite is 92 passed / 1 failed.
2. Fix failure 2 ("a prepended tool bubble restores its expansion
   state"): the TEMP DEBUG print after `bubble.click()` never fires, so
   the failure is BEFORE it — move the debug print to the top of the
   test and dump `messageDivs().length`, `messageDivs()[0].tagName`,
   `messageDivs()[0].children.map(c => c.tagName)`, and
   `chat.state.renderedFrom` to identify the failing assertion (likely
   `first.find((c) => c.tagName === "TOOL-BUBBLE")` returning null —
   check whether the prepended wrapper/bubble is present and what its
   tagName actually is after the fragment insert + upgrade).
3. Remove all TEMP DEBUG blocks from chat.test.js.
4. Re-run `node tests/chat.test.js` (expect 93 green), then
   `node tests/run-all.js` and `python run_tests.py` — must stay green.
5. Commit with a concise message noting the rAF-scroll-handler-vs-sentinel
   choice.

## Notes

- No server/API/schema changes; no new dependencies; WINDOW = 100 constant.
- `state.expandedSeqs` is seq-keyed, so expansion survives prepends and
  re-renders for free (verified by the new tool-bubble test).
- Uncommitted workspace changes: chat.js, chat-messages.js, chat-window.js
  (new), foot.html, tests/load.js, tests/harness.js, tests/chat.test.js.
# JS test harness: exit-hang fix + runs.test.js stall investigation

Date: 2026-12-11 (chats: "Fix JS test harness exit hang", "Node.js profiler for exit hang investigation")
Status: RESOLVED. Harness fix committed (2a6bf33); runs.test.js stall root-caused
and FIXED (af74290). See "Part 2b — resolution" below and investigations/jsdiag/.

## Part 1 — the harness fix (DONE, committed as 2a6bf33)

The original complaint (from loop `.ralph/20261211-093505-526281`): a failing
test looked like a hang because the process never exited and the agent kept
wrapping runs in `timeout 30..120`.

Findings from direct experiments (all fast, foreground):

1. `run()` in `ralphman/tests/harness.js` ALREADY ended with
   `process.exit(failed > 0 ? 1 : 0)` — present since before the loop ran.
   A plain failing test exits cleanly in <0.1s with code 1. So the
   "doesn't exit on failure" theory from the previous chat was WRONG for
   the simple case.
2. The REAL silent-exit pathology found by experiment: a test whose
   promise never settles, with nothing else holding the event loop, makes
   Node hit `beforeExit` and exit with code 0 and NO summary line —
   indistinguishable from success, and looks like "nothing happened".
3. A test that leaves a ref'd timer pending does NOT prevent exit, because
   `process.exit()` is called explicitly.

Fix committed (harness.js only, commit 2a6bf33):
- Per-test timeout: each test runs under `withTimeout(fn, TEST_TIMEOUT_MS)`
  (default 30s, override via `HARNESS_TEST_TIMEOUT_MS` env var). A wedged
  test is reported as `✗ <name> / test timed out after Nms` and the run
  CONTINUES with the remaining tests.
- The timeout timer is deliberately ref'd (NOT unref'd): an unref'd timer
  would let Node exit via beforeExit before it fires when nothing else
  holds the loop — the exact silent-exit-0 pathology from finding #2.
- `run()` still force-exits with the failure count after printing the
  summary (comment added explaining why).

Verified: failing test exits 1 in 0.08s; hanging test (with
HARNESS_TEST_TIMEOUT_MS=200) is reported and the run continues; 11 of 12
test files pass unchanged.

## Part 2 — runs.test.js stall (OPEN BUG, not fixed)

`ralphman/tests/runs.test.js` (27 tests) stalls partway through. With the
new harness timeout it now terminates (status=1) instead of hanging, but
the underlying stall remains.

### What was established (via capped bisect probes, 2GB heap + wall-clock kill)

- Tests 1–6 pass in ~0.2s.
- The stall begins at/after test 6 ("adding and removing runs reconciles
  the list by id"). A prefix truncated after test 6 passes; adding test 7
  ("re-render keeps the same iteration list item nodes") makes the run
  never finish.
- BUT test 7 in ISOLATION (standalone repro with mutation counters on the
  fake DOM) completes in 0.12s with only 17 DOM appends. So the stall is
  NOT a simple infinite loop in test 7's own code — it depends on state
  left behind by earlier tests in the same process.
- A full-file run with HARNESS_TEST_TIMEOUT_MS=5000 took ~74s and exited
  status=1: i.e. multiple tests are each burning the full 5s timeout
  (wedged), consistent with cross-test contamination rather than one bad
  test.

### Prime suspect: shared custom-element registry + re-upgrade on move

`harness.js` has a process-global `sharedCustomElements()` registry
(line ~707). Every `loadClientModules()` call (once per test, via
`setup()`) re-runs `customElements.define("tool-bubble", ToolBubbleElement)`
with a NEW class from a NEW vm context, overwriting the registry entry.
Old nodes from earlier tests' DOMs still carry the old class's closures.

The upgrade path has no "already upgraded" guard:
- `appendChild`/`insertBefore` (harness.js ~262–283) always call
  `_upgradeOnInsert(child)`.
- `_upgradeOnInsert` (~302) calls `registry.upgrade(child)`.
- `registry.upgrade` (~714) looks up by `node.tagName.toLowerCase()` and
  calls `node.upgradeWith(ctor)` with NO check whether the node is already
  an instance of that class.
- `upgradeWith` (~384) constructs a brand-new element instance
  (`new ctor(tag)`), which runs the element constructor: `attachShadow()`
  + `root.innerHTML = TOOL_BUBBLE_TEMPLATE` → `parseFragment` →
  appendChild per child node.

Consequence: every time an already-upgraded `<tool-bubble>` node is MOVED
(e.g. `renderList` in dom.js calls `container.insertBefore(entry, next)`
during reconciliation), the node is re-upgraded: a fresh ToolBubbleElement
with a fresh shadow tree is constructed and the old node is discarded.
`runs.js` `buildCollapsible` creates a tool-bubble per event; `renderEvents`
re-renders on every `openIteration`/`setEventFilter`; `renderList` moves
nodes. Each move = one full element construction + template parse.

This is wasteful (O(nodes × moves) constructions) and, combined with the
shared registry being overwritten by each test's fresh vm context, is the
leading hypothesis for the stall: nodes upgraded against a STALE class
from a previous test's context, whose closures reference the previous
test's (possibly torn-down) DOM, can trigger pathological re-entry or
unbounded growth when re-upgraded/moved.

NOTE: the re-upgrade-on-move was traced as "wasteful but not provably
infinite" in isolation. The 20GB+ memory blowups observed when running
the full file uncapped were NOT reproduced under the 2GB cap — under the
cap the process either finishes or gets killed by the wall-clock, so the
exact allocation site is still unconfirmed.

### Part 2b — RESOLUTION (chat: "Node.js profiler for exit hang investigation")

The stall was root-caused and fixed using Node's BUILT-IN diagnostics
(no external profiler needed), run under a 512MB cap so the process
OOMs in ~3s instead of eating 20-55GB:

    node --max-old-space-size=512 --report-on-fatalerror \
      --heapsnapshot-near-heap-limit=2 runs.test.js

`--heapsnapshot-near-heap-limit` makes Node write a heap snapshot and
exit by itself near the limit — the reliable "force exit but keep the
diagnostics" mechanism (parent-side taskkill watchdogs were unreliable
on Windows and let the process escape).

Findings from the artifacts (investigations/jsdiag/):

1. The OOM report showed the memory in `large_object_space` (501MB of
   512MB) — it WAS V8 heap, just in giant objects.
2. The heap snapshot was decisive: 480MB of ~487MB live heap was
   STRINGS — `util.inspect` dumps of live FakeElement trees (151.9MB,
   105.9MB, 105.1MB each). FakeElement nodes back-reference
   `_ownerDocument` (which holds body, byId, every element), so
   inspecting one node recursively formats the ENTIRE document with
   circular refs expanded. Trigger: failed `toBe` assertions on DOM
   nodes — assert's default failure message inspects both values.
3. Root-cause chain: re-upgrade-on-move (no already-upgraded guard in
   `registry.upgrade`) → node identity swap → keyed-render `toBe`
   assertions fail → catastrophic inspect formatting → OOM/stall. The
   "prime suspect" hypothesis above was correct; the memory blowup was
   the failure-message formatting amplifying it.

Fix (committed as af74290, harness.js only):
- Already-upgraded guard: `upgradeWith()` returns early when
  `this instanceof ctor`; `registry.upgrade()` skips already-upgraded
  nodes. Eliminates the identity swap and the O(nodes × moves)
  constructions.
- `formatForMessage()`: depth-capped, truncated `util.inspect` for all
  assertion failure messages instead of `String(actual)` / assert
  defaults. A failing DOM assertion is now a readable message, not a
  150MB string.
- `innerHTML = ""` now detaches children (`parentNode = null`) like a
  real browser, so renderList's reuse map can't pick up stale children
  after a clear.

Verified: runs.test.js completes in ~0.2s under the 512MB cap (was:
OOM at test 7; 74s with 5s timeouts; 20-55GB uncapped). 25/27 pass.
The 2 remaining failures ("re-render keeps the same iteration list item
nodes", "adding and removing iterations reconciles the list by number")
are PRE-EXISTING WIP test/app mismatches from the uncommitted goal-03
work: `openRun` clears `iterationList` via `innerHTML = ""` (runs.js
line 96), so node-identity assertions can never hold. With the keyed
renderList that clear is redundant; removing it would make the WIP
tests pass. Left alone per the goal-03 ownership boundary.

### Suggested next steps (conservative) — SUPERSEDED by Part 2b

1. Add an "already upgraded" guard: in `registry.upgrade`, skip if
   `node instanceof ctor` (or set a `_upgraded` flag in `upgradeWith` and
   check it in `_upgradeOnInsert`). This alone should eliminate the
   re-upgrade-on-move waste and may fix the stall.
2. Alternatively/additionally: make the registry per-document instead of
   process-global, so each test's vm context defines its own classes and
   stale-class contamination is impossible. (Bigger change; the comment at
   harness.js ~628 says the sharing is deliberate, so weigh carefully.)
3. Reproduce with ONE capped foreground run:
   `node --max-old-space-size=2048 runs.test.js` with
   `HARNESS_TEST_TIMEOUT_MS=5000`, reading the per-test ✓/✗ output to see
   exactly which tests time out. Do NOT run uncapped — uncapped runs have
   consumed 20–55GB.
4. Do NOT run `run-all.js` or multiple test files concurrently; that is
   what produced the 55GB incident.

### Process lessons from this chat

- The dedupe guard blocks repeated identical commands; vary the command
  shape or use read_file when re-reading.
- Never spawn test runs without `--max-old-space-size` and a wall-clock
  kill from the parent.
- The previous chat's conclusion ("harness doesn't exit on failure") was
  partly wrong; the real harness defects were the silent beforeExit-0 path
  and the lack of a per-test timeout. Both are now fixed.

### Process lessons from the profiler chat ("Node.js profiler for exit hang investigation")

- **Node's built-in diagnostics are the first tool to reach for on a
  runaway process.** `--report-on-fatalerror`, `--heapsnapshot-near-heap-limit=N`,
  `--heap-prof`, `--cpu-prof`, and `--trace-gc` need no external tooling and
  work fine under a memory cap. The whole diagnosis took one capped run.
- **`--heapsnapshot-near-heap-limit` is the reliable "force exit but keep
  the diagnostics" mechanism.** When the heap approaches the limit, Node
  writes a full heap snapshot and exits by itself — before the process can
  eat the machine. Parent-side watchdogs (polling RSS, taskkill) proved
  unreliable on Windows: the child tree escaped the kill and grew to 30GB.
- **`--max-old-space-size` only caps the V8 old space.** If growth is in
  external memory the cap won't fire. Check the diagnostic report's
  `javascriptHeap.heapSpaces` to see WHERE the memory actually is
  (here: `large_object_space`, i.e. giant strings — still V8 heap, so the
  cap did work once the real allocator was known).
- **A heap snapshot answers "where is the memory" in one shot.** Parsing
  the snapshot's node table by type showed 480MB of 487MB was strings,
  and the top strings were `util.inspect` dumps — pointing straight at the
  failure-message formatting as the amplifier. No profiler sampling needed.
- **Bisect with bounded in-process repros before profiling.** Hand-built
  repros of tests 1-8 (512MB cap, per-step timing) ruled out the test code
  itself and localized the pathology to the harness's failure path, which
  is what made the snapshot evidence interpretable.
- **Never pass live object graphs to `String()`/`util.inspect`/assert
  defaults in test harnesses.** Any node that back-references its document
  turns a failed assertion into a 100-150MB string. Depth-capped,
  truncated formatting (`formatForMessage`) is mandatory.
- **When a fix lands, re-run the full suite under the same cap and check
  the failure list against the WIP boundary.** The 2 remaining failures
  were pre-existing goal-03 WIP mismatches, not regressions — verifying
  that (stash the fix, re-run, compare) kept the commit honest.

## Files touched

- `ralphman/tests/harness.js` — committed (2a6bf33): per-test timeout +
  comments; committed (af74290): already-upgraded guard,
  formatForMessage, innerHTML detach. No other files changed by these
  chats.
- `investigations/jsdiag/` — diagnostic artifacts: README, heap snapshot,
  OOM report + console output, bounded repro script.
- Working tree still has unrelated modifications from goal 03 work
  (chat.js, goals.js, runs.js, settings.js, chat.test.js, runs.test.js,
  GOAL.md, PROGRESS.md, goals/*.md) — NOT part of this fix, left alone.
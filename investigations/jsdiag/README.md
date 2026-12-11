# jsdiag — runs.test.js stall: diagnostic artifacts

Companion to `../js-test-harness-exit-hang-and-runs-stall.md` (Part 2).
Fix committed as ralphman `af74290`.

## What cracked it

The stall/memory blowup was diagnosed with Node's built-in diagnostics,
run under a hard cap so the process dies fast instead of eating 20-55GB:

    cd ralphman/tests
    HARNESS_TEST_TIMEOUT_MS=5000 node --max-old-space-size=512 \
      --report-on-fatalerror --report-directory=<this dir> \
      --heapsnapshot-near-heap-limit=2 runs.test.js

`--heapsnapshot-near-heap-limit` makes Node write a heap snapshot and
exit by itself when the heap approaches the limit — no external watchdog
needed (parent-side taskkill watchdogs proved unreliable on Windows).

## Findings

- The OOM report showed memory in `large_object_space` (501MB of
  512MB); external memory was tiny, so `--max-old-space-size` alone was
  the right cap once the real allocator was known. (The report JSON was
  deleted from the repo: Node's `--report-*` dumps the full process
  environment, which contained a live Hugging Face token — GitHub push
  protection blocked the push. Lesson: scrub or exclude diagnostic
  reports before committing; the findings below are all preserved here.)
- Heap snapshot (`runs-stall.heapsnapshot`): 480MB of ~487MB live heap
  was **strings** — `util.inspect` dumps of live FakeElement trees
  (151.9MB / 105.9MB / 105.1MB each). FakeElement nodes back-reference
  `_ownerDocument`, so inspecting one node recursively formats the whole
  document with circular refs expanded. Triggered by failed `toBe`
  assertions on DOM nodes (assert's default message formatting).
- Root cause chain: re-upgrade-on-move (no already-upgraded guard in
  `registry.upgrade`) → node identity swap → keyed-render `toBe`
  assertions fail → catastrophic inspect formatting → OOM/stall.

## Files

- `runs-stall.heapsnapshot` — heap snapshot (open in Chrome DevTools
  Memory panel; load as heap snapshot).
- The OOM console output, diagnostic report JSON, and the bounded
  in-process repro script were deleted from the repo (the report
  contained a leaked environment token; see above). The repro method is
  described in the investigation doc's process lessons.

## Post-fix verification

`runs.test.js` completes in ~0.2s under the same 512MB cap. 25/27 pass;
the 2 failures are pre-existing WIP test/app mismatches in the
uncommitted goal-03 work (`openRun` clears `iterationList` via
`innerHTML = ""`, so node-identity assertions can't hold), unrelated
to the harness fix.

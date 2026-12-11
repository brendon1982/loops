# search-file-e2e — `search_file` end-to-end verification harness

Companion to the Goal 40–43 `search_file` work (commits `49a9609`
registration, `66a3801` intent signature, `2233400` prompt tuning +
verification). This folder holds the throwaway harness used to verify
Goal 43's end-to-end acceptance criteria against the live model
endpoint.

## Why this exists

The motivating observation: a small local model (Qwen4-35B-A3B, 3B
active params) debugging a test failure in `board.js` burned ~70 steps
on grep/sed search-then-display chains
(`grep -n "function X" f && sed -n "$(grep ...),+25p" f`), drifting
across slightly different queries instead of committing to a
hypothesis. The duplicate ladder didn't catch it because every command
had a different grep pattern (different intent key, count 1 each).

The fix was a `search_file` tool that fuses locate-and-show into one
call: literal-by-default matching with a `regex` flag, `context_lines`
around each match (so the model sees the whole function body, not just
the signature line), `max_matches` truncation, and directory recursion.
See `tools/search_file.py` and the Goal 40–43 goal files in git history.

## What the harness does

`e2e_search_file_harness.py` runs the real loop engine
(`ralphman.loop.engine.run_loop`) against the live endpoint with a
synthetic locate-and-show goal — "locate `wireStream` in
`ralphman/static/js/board.js` and understand its body" — the exact task
pattern that previously caused the 70-step drift. It:

1. Records every tool call via a `RecordingSink` (which tool, which
   step, what arguments).
2. Checks the three Goal 43 acceptance criteria:
   - the model reaches for `search_file` instead of grep/sed chains;
   - results include context lines (the function body, not just the
     match line);
   - the duplicate ladder stays quiet on a single legitimate search
     (no false positives).
3. Prints the tool-call sequence, truncated `search_file` results, any
   duplicate-ladder events, and the final model output.

It is bounded to `max_iterations=1, max_steps=12` — a quick smoke test,
not a full loop run.

## Result

Live-endpoint runs showed the model choosing `search_file` first, in
**2 steps total** (down from ~70 wandering steps), with context lines
in the results and no duplicate-ladder false positives.

## Running it

    python investigations/search-file-e2e/e2e_search_file_harness.py

Requires a live API key (`RALPH_API_KEY` or `OPENAI_API_KEY`) and the
loop engine importable from the workspace root. It does not modify any
files; it only reads `board.js` and prints observations.

## Status

Throwaway. Kept as a record of how Goal 43 was verified and as a
potential smoke test for future prompt/tool changes. If it starts
drifting out of date (e.g. `wireStream` moves), update the `GOAL`
constant's target function or delete the folder.
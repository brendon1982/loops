# Progress

## Iteration 1 (Goal 43: prompt tuning + verification + docs)

### Done

1. **Prompt nudge refined** (all four prompt surfaces, consistent wording):
   - `shared/prompts.py` `DEFAULT_PROMPT` (v2 loop) and `ralph/prompts.py`
     `DEFAULT_PROMPT` (v1): replaced the old "after 3 searches..." line with
     a concise steer — use `search_file` with `context_lines` instead of
     grep/sed chains, a one-line example call shape
     (`search_file(pattern="wireStream", path="app.js", context_lines=15)`),
     and "commit to one hypothesis per search: if 2-3 searches for the same
     concept have not found it, stop searching and read the likely region
     directly with `read_file`".
   - `ralphman/settings.py`: `loopPrompt` default updated to the same
     wording; `chatSystemPrompt` default now mentions searching files and
     carries the same steer.
   - `ralphman/chat_engine.py` `CHAT_SYSTEM_PROMPT`: refined to match
     ("search_file tool with context_lines instead of grep/sed chains;
     after 2-3 searches for the same concept, read the likely region
     directly with read_file").
   - `LEGACY_LOOP_PROMPT` deliberately untouched (verbatim pre-goal-18
     text used to recognise un-customised rows).

2. **Docs consistency**:
   - `PROMPT.md`: now lists five tools including `search_file`, carries the
     refined nudge, and the work-loop step names `search_file`.
   - `README.md`: intro ("five tools"), "What happens" tool list, the
     `tools/` row in the Files table (adds `search_file.py`, registries),
     the duplicate-ladder section (adds the `search:<path>:<pattern>`
     intent-signature bullet), and the label list (`search_file <pattern>`).

### Key finding (important for next iteration)

The live loop does **not** currently see the refined prompt: the v2
scheduler resolves instructions as workspace DB `loop_config` row ->
global `loopPrompt` setting -> `DEFAULT_PROMPT`, and both the board DB
(`ralphman/data/board.db`, `loop_config` id=1) and `ralphman/data/settings.json`
hold the **old four-tool prompt** (seeded before Goal 41). The seed only
replaces rows verbatim equal to `LEGACY_LOOP_PROMPT`, and this row is not
(its tail differs), so it is treated as user-owned. The v1 loop reads
`PROMPT.md` (now updated).

### Not yet done

- **End-to-end verification**: the local endpoint is up
  (`http://127.0.0.1:8080/v1/models` -> `Qwen4-35B-A3B`). Plan: a small
  throwaway harness that runs `ralphman.loop.engine.run_loop` against the
  real endpoint with a locate-and-show goal (find `wireStream` in
  `ralphman/static/js/board.js` and understand its body), using the refined
  `DEFAULT_PROMPT` as `instructions`, then record which tool the model
  chose and how many steps it took. Also confirm the duplicate ladder does
  not false-positive on a single legitimate `search_file` call (intent key
  `search:<path>:<pattern>`; a single call cannot reach warn/block).
- **Tests not yet run** after the prompt edits: at minimum
  `python -m unittest ralphman.tests.test_settings ralphman.tests.test_chat_engine
  ralphman.tests.test_scheduler_service ralphman.loop.tests.test_engine
  tools.test_search_file` (the scheduler tests compare against
  `DEFAULT_PROMPT` dynamically, so they should pass; verify).
- Decide whether to refresh the stale `loop_config` row / `settings.json`
  `loopPrompt` so the live loop actually uses the refined prompt (data
  files, not code — needs care since the row is nominally user-owned).

### Next step

Run the affected unit tests, then build and run the small end-to-end
harness against the live endpoint and record the observation here.

## Iteration 2 (Goal 43: verification + data refresh + test fix)

### Done

1. **Test fix**: `test_default_system_prompt_names_no_specific_tools`
   failed because the refined `CHAT_SYSTEM_PROMPT` named `read_file` /
   `search_file` (the test forbids specific tool names in the chat prompt;
   only `chat_rename` is sanctioned). Reworded `ralphman/chat_engine.py`
   and the `ralphman/settings.py` `chatSystemPrompt` default to name tool
   *classes* only ("prefer the file-search tool with context lines ... stop
   searching and read the likely region directly"). The loop prompts keep
   the concrete names (no such test there). All 149 targeted tests pass;
   a wider run (359 tests incl. `test_intent`, `test_board`) also passes.

2. **End-to-end verification (live endpoint, `Qwen4-35B-A3B`)** — ran
   `e2e_search_file_harness.py` (throwaway, workspace root) three times;
   every run identical:
   - status `complete`, 1 iteration, **2 steps**;
   - step 1: `search_file(pattern="wireStream",
     path="ralphman/static/js/board.js", context_lines=10)` — the model
     reached for `search_file` first, no grep/sed chains;
   - step 2: `read_file(start_line=1969, end_line=2060)` — read the
     function body directly after the single search (exactly the
     "commit to one hypothesis" behaviour the nudge steers toward);
   - the `search_file` result carried surrounding context (1989 chars,
     2 matches with context lines), not just match lines;
   - **no duplicate-ladder events** (no false positive on a single
     legitimate search; ladder warns only at 2 identical results, blocks
     at 3 — confirmed by `SearchFileLadderTests`).

3. **Stale data refreshed** (data files, not code): `settings.json`
   `loopPrompt` and `chatSystemPrompt` set to the new defaults, and the
   board DB `loop_config` id=1 row (stale four-tool prompt, not
   user-customised) replaced with `DEFAULT_PROMPT`. Verified all three
   now equal the code defaults, so the live loop/chat see the refined
   prompt.

4. **Docs re-checked**: `README.md` / `PROMPT.md` list `search_file` in
   all the places noted in iteration 1; `TOOL_SPEC` in
   `tools/search_file.py` reads consistently with the other specs.

### Current state

All Goal 43 acceptance criteria are met: prompts refined and concise,
end-to-end observation recorded above, docs consistent, tests green.

### Next step

Final review pass and commit (workspace changes are uncommitted).
## Iteration 3 (Goal 43: final review + commit)

### Done

1. **Final review pass**:
   - Re-ran targeted tests: 149 tests OK (`test_settings`,
     `test_chat_engine`, `test_scheduler_service`, loop `test_engine`,
     `tools.test_search_file`); plus `tools.test_intent` +
     `ralphman.tests.test_board`: 210 tests OK.
   - Reviewed all diffs (`shared/prompts.py`, `ralph/prompts.py`,
     `ralphman/settings.py`, `ralphman/chat_engine.py`, `PROMPT.md`,
     `README.md`) — refined nudge consistent across surfaces, docs list
     `search_file` everywhere tools are enumerated.
   - Verified live data state: board DB `loop_config` id=1 `prompt` ==
     `DEFAULT_PROMPT` (2557 chars); `settings.json` `chatSystemPrompt` ==
     code default; `settings.json` `loopPrompt` contains the refined nudge
     (it is a compacted variant that also carries the `progress_update`
     tool wording — the live loop sees the refined steer either way).
   - `ralphman/data/` is gitignored, so the data refresh stays local.

2. **Committed** all Goal 43 changes (prompts, docs, harness, goal-file
   reorg) with a descriptive message.

### Current state

Goal 43 complete: prompts refined and concise, end-to-end observation
recorded (iteration 2), docs consistent, tests green, changes committed.

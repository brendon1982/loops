# Progress

## Iteration 2 (2026-12-08)

### Done

1. **Settings file copy (goal item 4)**: updated `ralphman/data/settings.json`
   `chatSystemPrompt` in place to the new default text (chosen: update the
   key rather than remove it, so the file keeps an explicit copy; the file
   is gitignored runtime data, so the change lives on disk for the running
   server and is not part of the commit).

2. **Fixed the loop-side reflection failure**: `ralph/iteration.py` imports
   `reflection_message` from `ralph/prompts.py` (a separate copy from
   `shared/prompts.py`), which still had the old single-argument signature —
   `tests/test_duplicate_flow` and `tests/test_duplicate_tools` failed with
   `TypeError: reflection_message() got an unexpected keyword argument
   'target'`. Updated `ralph/prompts.py` `reflection_message` to accept
   `target: str | None = None` and interpolate a file-target hint (read the
   whole region in one `read_file` call with the target path) when a target
   is known. The loop's tool set has no Tree-sitter tools, so the hint
   there names only `read_file` (unlike the shared/chat version, which also
   names `code_outline` / `code_symbol_at`).

3. **Full suite verified**: `python run_tests.py` — VERDICT: PASS,
   161 modules / 2028 Python tests / 0 failures, JS 19 files / 0 failed.
   (One earlier full run showed a single failure in
   `ralphman/tests/test_data_dir_guardrail`; it passes in isolation and on
   re-run of the full suite — flaky under parallel load, unrelated to this
   change.)

### Goal status

All five goal items are complete:
1. Tree-sitter tool guidance ported into the chat prompt default
   (`ralphman/settings/defaults.py`).
2. Fragmented-read rule added to the chat prompt.
3. Chat-specific parts (tool inventory, chat_rename, title line) kept.
4. `ralphman/data/settings.json` updated to the new text (documented above).
5. Tool-aware reflection messages: `shared/prompts.py`
   (`reflection_message` / `chat_reflection_message` + `target_hint`) and
   `ralph/prompts.py` (`reflection_message`); callers
   (`ralphman/chat_engine/turn.py`, `ralph/iteration.py`) pass the target
   from the duplicate ladder's call metadata.

Tests: prompt-content tests in `test_chat_engine_system.py` and
`test_settings_defaults.py`; reflection test in
`test_chat_engine_duplicates.py`; full suite passes.
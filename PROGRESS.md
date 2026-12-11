# Progress — Goal F4: Context-pressure nudge — COMPLETE

## Done this iteration

- **Fixed the stale-history bug** in `run_chat_turn`
  (`ralphman/chat_engine.py`): after each tool result is persisted
  (`_add("tool", result, tool_call_id=call_id)`), `history` is now
  refreshed via `store.list_messages(chat_id)` (same pattern the compact
  branch already used). The nudge check at the next model call now sees
  freshly stored tool results, so the keep-recent guard correctly
  identifies older compactable groups. The three failing nudge tests
  (`test_nudge_injected_when_percent_at_or_above_threshold`,
  `test_nudge_injected_at_most_once_per_turn`,
  `test_nudge_threshold_setting_is_honoured`) now pass.
- **Added `compactAtPercent` settings tests**
  (`ralphman/tests/test_settings.py`): default 80; non-int values
  ("80", True, 1.5) rejected; 0/101/-5 rejected with the range message;
  1/80/100 accepted.
- **Added the missing system-prompt test**
  (`test_system_prompt_mentions_compact_tool` in
  `ralphman/tests/test_chat_engine.py`): the compact-tool note rides on
  every system message even with a user-configured `chatSystemPrompt`.

## Verification

- `python -m unittest ralphman.tests.test_chat_engine` → 54 tests OK.
- `python -m unittest ralphman.tests.test_settings` → 84 tests OK.
- `python run_tests.py` → 16/16 test files passed, RESULT: PASS
  (js: PASS).

## Goal status

All Definition-of-done items are met:

1. Threshold nudge: at most one per turn, injected when the last known
   usage percent >= `compactAtPercent` (default 80) and something is
   compactable; advisory only, never force-compact.
2. System prompt: `COMPACT_TOOL_NOTE` appended to every system message.
3. User-initiated path: the system-prompt note + the F2 `compact` tool
   make "please compact the conversation" work; no new route, no UI
   button (out of scope).
4. Meter feedback: `last_usage_percent` is computed from each call's
   fresh usage, so after a mid-turn compaction the next
   `context_usage` event shows the recovered headroom
   (`test_meter_recovers_after_compaction`).
5. Tests: all five required cases covered and passing.
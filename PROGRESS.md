# Goal F3 progress — strip compacted tool results from the API view

## Status: COMPLETE

All items of the goal are implemented and verified.

### 1. `build_chat_messages` group-aware stripping (`ralphman/chat_engine.py`)
- `strip_compacted` defaults to **True**; with compactions present the
  builder applies the group-atomicity rules:
  - Rule 1: a stripped tool result's message is omitted.
  - Rule 2: an assistant message whose `tool_calls` all point at stripped
    results loses the array; empty content → whole message omitted,
    non-empty content → kept as a plain content message.
  - Rule 3: partially-stripped arrays are edited down to the survivors.
  - Rule 4: the compact tool's own result is never in the compacted set
    (F2's keep-recent guard), so its assistant message stays intact.
- No-compactions path is byte-identical to the pre-F3 plain path;
  `strip_compacted=False` opt-out unchanged.

### 2. Turn wiring (`run_chat_turn`)
- Loads the chat's compactions at turn start via `_load_compactions`
  (defensive: unreadable store → empty list) and builds the API list
  with `strip_compacted=True`.
- After each **successful** compact tool execution (name == "compact",
  result not starting with "error:"), refreshes the compaction list,
  re-reads history from the store, and rebuilds the in-memory `messages`
  list — a mid-turn compaction takes effect on the next model call.
  Note: the compact result itself is persisted *after* the loop, so the
  rebuild does not include it in the same call; it reaches the model on
  the next turn's build (asserted in the turn test).

### 3. UI rendering (minimal)
- `chat_api.get_chat`: new `_mark_compacted_messages` helper sets
  `compacted=True` on tool messages whose `tool_call_id` is in the
  chat's compaction set (display-only; stored messages untouched,
  lookup failure → no flags, never breaks the view).
- `chat.js`: the `message.role === "tool"` branch adds the
  `chat-message-compacted` class and a one-line "compacted" marker
  div when `message.compacted` is set.
- `chat.css`: `.chat-message-compacted-marker` styling (small, muted,
  italic).

### 4. Tests (all passing)
- Builder (`tests/test_chat_engine.py`, 45 tests OK):
  - all-stripped + empty content → both messages omitted;
  - partially-stripped array → edited to the survivor, message stays;
  - all-stripped + non-empty content → plain assistant message kept;
  - two accumulated compactions both apply;
  - opt-out flag and no-compactions baselines unchanged.
- Turn (`test_mid_turn_compaction_strips_the_next_model_call`): a
  recording fake sees the stripped list on the call after the compact
  (compacted result gone, group-consistent: every tool message has a
  matching call and vice versa); the next turn sees the summary
  anchored in the compact result; the stored transcript is unchanged
  (byte-identical prefix, +8 new messages).
- Endpoint (`test_get_chat_marks_compacted_tool_messages`): the flag
  is set on the compacted tool message only; nothing persisted.
- JS (`tests/chat.test.js`): a compacted tool bubble renders the
  marker; an unflagged one does not.

### Verification
- `python -m unittest tests.test_chat_engine` → 45 tests, OK.
- `python -m unittest tests.test_chat_endpoints` → 25 tests, OK.
- `node tests/chat.test.js` → 80 passed, 0 failed.
- `python run_tests.py` → 16/16 test files passed, RESULT: PASS.